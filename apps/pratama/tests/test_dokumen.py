"""Tahap 6 revisi mentor: Formulir Pratama (Klinik, Puskesmas, Balai Pengobatan, Praktik Dokter Bersama) memakai dokumen
legalitas dan Rekap SIP Dokter yang sama dengan RS.

Semua data fiktif: PDF sintetis ber-text layer, Excel dibuat openpyxl di memori, storage temporary, tanpa OCR engine nyata.
"""

import io
from datetime import date

from django.test import TestCase, override_settings
from django.urls import reverse
from pypdf import PdfReader

from apps.documents.models import SLUG_BUKTI, Dokumen, HasilEkstraksi, JenisDokumen
from apps.documents.tests.fixtures import DokumenTestMixin, unggah_pdf
from apps.faskes.models import JenisFaskes
from apps.pratama import dokumen, katalog
from apps.pratama.models import FormulirPratama
from apps.sdm import katalog as katalog_sdm
from apps.sdm import rekap
from apps.sdm.models import AspekSDM, DokterRekapSIP
from apps.sdm.tests.excel_uji import file_template
from apps.sdm.tests.test_rekap_sip import ekstraktor_teks, unggah_sip

from .test_pratama import jawaban_max

IDENTITAS = dict(alamat="Jl. Sintetis No. 1", kode_pos="00123", nomor_telepon="081200000001", email="klinik@example.test",
                 npwp="01.234.567.8-901.000", status_kepemilikan="Swasta", dokter_penanggung_jawab="dr. Sintetis",
                 telepon_dokter="081200000002", nama_pemilik="Pemilik Sintetis", telepon_pemilik="081200000003",
                 email_pemilik="pemilik@example.test")
DATA_IZIN = {"nomor": "503/0001/IO/UJI/2025", "tanggal_terbit": "2024-12-02", "tanggal_mulai_berlaku": "2025-01-01",
             "tanggal_berakhir": "2030-12-31"}
DOKUMEN_LEGALITAS = (dokumen.BUTIR_IZIN, dokumen.BUTIR_SIP, dokumen.BUTIR_NPWP, dokumen.BUTIR_BPJS)


@override_settings(KLASIFIKASI_FASKES_AKTIF=True, FORMULIR_PRATAMA_AKTIF=True, AUTH_WAJIB=False)
class DokumenPratamaTests(DokumenTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.klinik = self.buat_faskes("KLN-UJI", "Klinik Fiktif", jenis_faskes=JenisFaskes.KLINIK)
        self.k = self.buat_kredensial(self.klinik)

    # --- bantuan ---
    def url(self, nama="pratama:formulir", *args):
        return reverse(nama, args=[self.k.pk, *args])

    def record(self):
        return FormulirPratama.objects.get(kredensial=self.k)

    def payload(self, aksi="simpan", **ubah):
        return {**IDENTITAS, **jawaban_max(), "revisi": str(self.record().revisi), "aksi": aksi, **ubah}

    def upload_izin(self):
        self.client.post(self.url("documents:upload", "izin-operasional"), {"izin-berkas": unggah_pdf()})
        return Dokumen.objects.get(kredensial=self.k, jenis=JenisDokumen.IZIN_OPERASIONAL, is_current=True)

    def konfirmasi_izin(self, izin, **ubah):
        data = {**DATA_IZIN, **ubah}
        return self.client.post(self.url("documents:konfirmasi", izin.pk), {f"dok{izin.pk}-{k}": v for k, v in data.items()})

    def upload_bukti(self, jenis):
        return self.client.post(self.url("documents:upload_bukti", SLUG_BUKTI[jenis]), {"berkas": unggah_pdf("bukti.pdf")})

    def upload_sip(self):
        """SIP = lampiran bukti (tanpa OCR); data dokter diisi lewat Template Excel Rekap SIP Dokter (3 dokter fiktif)."""
        self.ekstraktor = ekstraktor_teks()
        response = self.client.post(self.url("documents:upload", "sip"), {"sip-berkas": unggah_sip()})
        self.client.post(self.url("pratama:upload_rekap_sip"), {"rekap-berkas": file_template()})
        return response

    def post_rekap(self, aksi="konfirmasi", **data):
        isian = {}
        for b in rekap.baris_rekap(self.k):
            isian.update({f"r{b.pk}-nama": b.nama, f"r{b.pk}-jenis": rekap.nilai_jenis(b), f"r{b.pk}-nomor_sip": b.nomor_sip,
                          f"r{b.pk}-berlaku_sampai": b.berlaku_sampai.isoformat() if b.berlaku_sampai else ""})
        return self.client.post(self.url("pratama:simpan_rekap_sip"), {"aksi": aksi, **isian, **data})

    def lengkapi_dokumen(self):
        self.konfirmasi_izin(self.upload_izin())
        self.upload_sip()
        self.post_rekap()
        self.upload_bukti(JenisDokumen.NPWP)
        self.upload_bukti(JenisDokumen.BPJS_KETENAGAKERJAAN)

    # --- legalitas ---
    def test_ya_tanpa_dokumen_tersimpan_sebagai_draft_dan_butir_ditandai(self):
        response = self.client.post(self.url(), self.payload())
        self.assertEqual(response.status_code, 200)
        form = response.context["form"]
        self.assertEqual(sorted(k for k in form.errors if k.startswith("legalitas_")), sorted(DOKUMEN_LEGALITAS))
        self.assertIn("Jawaban Ya memerlukan file NPWP. Upload filenya atau pilih Tidak.", form.errors[dokumen.BUTIR_NPWP])
        self.assertIn("yang sudah dikonfirmasi admin dan masih berlaku", form.errors[dokumen.BUTIR_IZIN][0])
        record = self.record()
        self.assertFalse(record.selesai)
        self.assertEqual(record.jawaban[dokumen.BUTIR_NPWP], "YA")  # draft tetap menyimpan jawaban sementara

    def test_bukti_npwp_dan_bpjs_tanpa_ocr_kembali_ke_formulir(self):
        for jenis in (JenisDokumen.NPWP, JenisDokumen.BPJS_KETENAGAKERJAAN):
            with self.subTest(jenis=jenis):
                response = self.upload_bukti(jenis)
                self.assertRedirects(response, f"{self.url()}#bukti-{SLUG_BUKTI[jenis]}", fetch_redirect_response=False)
        self.assertFalse(HasilEkstraksi.objects.filter(dokumen__kredensial=self.k).exists())
        evaluasi = dokumen.evaluasi(self.k)
        self.assertTrue(evaluasi[dokumen.BUTIR_NPWP].dasar_ya and evaluasi[dokumen.BUTIR_BPJS].dasar_ya)
        self.assertFalse(evaluasi[dokumen.BUTIR_IZIN].dasar_ya)

    def test_bukti_sertifikat_sdm_tidak_ada_pada_formulir_pratama(self):
        response = self.upload_bukti(JenisDokumen.SERTIFIKAT_HIPERKES)
        self.assertEqual(response.status_code, 404)
        self.assertFalse(Dokumen.objects.filter(kredensial=self.k).exists())

    def test_panduan_praktik_klinis_khusus_rs_tidak_ada_pada_formulir_pratama(self):
        response = self.client.post(self.url("documents:upload_bukti", SLUG_BUKTI[JenisDokumen.PANDUAN_PRAKTIK_KLINIS]),
                                    {"berkas": unggah_pdf("ppk.pdf")})
        self.assertEqual(response.status_code, 404)
        self.assertFalse(Dokumen.objects.filter(kredensial=self.k).exists())
        self.assertNotIn("bukti-panduan-praktik-klinis", self.client.get(self.url()).content.decode())

    def test_izin_operasional_dibaca_dikonfirmasi_lalu_menjadi_dasar_ya(self):
        izin = self.upload_izin()
        self.assertEqual(HasilEkstraksi.objects.filter(dokumen=izin).count(), 1)
        self.assertFalse(dokumen.evaluasi(self.k)[dokumen.BUTIR_IZIN].dasar_ya)
        response = self.konfirmasi_izin(izin)
        self.assertRedirects(response, f"{self.url()}#dokumen-{izin.pk}", fetch_redirect_response=False)
        self.assertTrue(dokumen.evaluasi(self.k)[dokumen.BUTIR_IZIN].dasar_ya)

    def test_konfirmasi_izin_tidak_valid_kembali_ke_formulir_dengan_pesan(self):
        izin = self.upload_izin()
        response = self.konfirmasi_izin(izin, tanggal_berakhir="")
        self.assertRedirects(response, f"{self.url()}#dokumen-{izin.pk}", fetch_redirect_response=False)
        self.assertFalse(dokumen.evaluasi(self.k)[dokumen.BUTIR_IZIN].dasar_ya)

    def test_izin_kedaluwarsa_ya_ditolak_juga_pada_draft(self):
        self.konfirmasi_izin(self.upload_izin(), tanggal_terbit="2014-12-01", tanggal_mulai_berlaku="2015-01-01",
                             tanggal_berakhir="2020-01-01")
        response = self.client.post(self.url(), self.payload(aksi="draft"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("kedaluwarsa", response.context["form"].errors[dokumen.BUTIR_IZIN][0])
        self.assertNotIn(dokumen.BUTIR_IZIN, self.record().jawaban)
        html = self.client.get(self.url()).content.decode()
        self.assertRegex(html, r'type="radio" name="legalitas_28" value="YA"[^>]*disabled')

    # --- Rekap SIP Dokter ---
    def test_sip_gabungan_rekap_dikonfirmasi_mengisi_butir_dokter(self):
        response = self.upload_sip()
        sip = Dokumen.objects.get(kredensial=self.k, jenis=JenisDokumen.SIP, is_current=True)
        self.assertEqual(response["Location"], f"{self.url()}#dokumen-{sip.pk}")
        self.assertEqual(len(rekap.baris_rekap(self.k)), 3)  # dokter umum, Sp.PD, dokter gigi
        revisi = self.record().revisi
        response = self.post_rekap()
        self.assertRedirects(response, f"{self.url()}#sdm", fetch_redirect_response=False)
        record = self.record()
        self.assertIsNotNone(record.rekap_dikonfirmasi_pada)
        self.assertEqual(record.revisi, revisi + 1)
        self.assertEqual(record.jawaban[dokumen.BUTIR_DOKTER_UMUM], dokumen.UMUM_SATU)
        self.assertEqual(record.jawaban[dokumen.BUTIR_DOKTER_SPESIALIS], dokumen.SPESIALIS_ADA)
        self.assertTrue(dokumen.evaluasi(self.k)[dokumen.BUTIR_SIP].dasar_ya)
        self.assertFalse(AspekSDM.objects.filter(kredensial=self.k).exists())  # model SDM RS tidak dibuat
        # Perubahan baris mengosongkan konfirmasi: SIP Ya kembali belum didukung.
        self.post_rekap("simpan", **{"baru0-nama": "dr. Eka Uji", "baru0-jenis": katalog_sdm.DOKTER_UMUM,
                                     "baru0-nomor_sip": "446/0904/SIP/UJI"})
        self.assertIsNone(self.record().rekap_dikonfirmasi_pada)
        self.assertFalse(dokumen.evaluasi(self.k)[dokumen.BUTIR_SIP].dasar_ya)
        self.post_rekap()
        self.assertEqual(self.record().jawaban[dokumen.BUTIR_DOKTER_UMUM], dokumen.UMUM_LEBIH)

    def test_rekap_tanpa_dokter_umum_tidak_mengisi_butir_dokter_umum(self):
        self.client.post(self.url("pratama:simpan_rekap_sip"), {
            "aksi": "konfirmasi", "baru0-nama": "drg. Gigi Fiktif", "baru0-jenis": katalog_sdm.DOKTER_LAINNYA,
            "baru0-nomor_sip": "446/0905/SIP/UJI"})
        jawaban = self.record().jawaban
        self.assertNotIn(dokumen.BUTIR_DOKTER_UMUM, jawaban)
        self.assertEqual(jawaban[dokumen.BUTIR_DOKTER_SPESIALIS], dokumen.SPESIALIS_TIDAK)

    def test_excel_rekap_menggantikan_tabel(self):
        self.upload_sip()
        berkas = file_template([("dr. Fajar Fiktif", "Dokter umum", "446/0101/SIP/UJI", date(2029, 1, 31)),
                                ("dr. Gita Fiktif, Sp.A", "Spesialis lain: Anak", "446/0102/SIP/UJI", "28/02/2029")],
                               nama="rekap-baru.xlsx")
        # Tabel sudah berisi: tanpa pilihan, tidak ada yang diubah.
        response = self.client.post(self.url("pratama:upload_rekap_sip"), {"rekap-berkas": berkas})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(rekap.baris_rekap(self.k)), 3)
        berkas.seek(0)
        response = self.client.post(self.url("pratama:upload_rekap_sip"), {"rekap-berkas": berkas, "rekap-mode_impor": "ganti"})
        self.assertRedirects(response, f"{self.url()}#rekap-sip", fetch_redirect_response=False)
        baris = rekap.baris_rekap(self.k)
        self.assertEqual([b.nama for b in baris], ["dr. Fajar Fiktif", "dr. Gita Fiktif, Sp.A"])
        self.assertEqual([b.halaman for b in baris], [2, 3])
        self.assertEqual(baris[1].spesialisasi_lainnya, "Anak")

    def test_halaman_pratama_memuat_template_excel_tanpa_status_ocr_sip(self):
        self.upload_sip()
        html = self.client.get(self.url()).content.decode()
        self.assertIn(reverse("sdm:template_rekap_sip", args=[self.k.pk]), html)
        self.assertIn("Upload Excel Rekap SIP Dokter", html)
        self.assertIn("Excel baris 2", html)
        self.assertNotIn("SIP terbaca", html)
        self.assertNotIn("halaman dibaca", html)
        response = self.client.get(reverse("sdm:template_rekap_sip", args=[self.k.pk]))
        self.assertEqual(response.status_code, 200)

    def test_halaman_formulir_memuat_dokumen_dan_rekap(self):
        html = self.client.get(self.url()).content.decode()
        self.assertIn('id="rekap-sip"', html)
        self.assertIn(self.url("pratama:simpan_rekap_sip"), html)
        self.assertIn(self.url("documents:upload", "izin-operasional"), html)
        self.assertIn('data-bukti-untuk="legalitas_30"', html)
        self.assertIn('data-bukti-untuk="legalitas_31"', html)
        self.assertNotIn('data-bukti-untuk="legalitas_32"', html)
        self.assertRegex(html, r'type="radio" name="legalitas_28" value="YA"[^>]*form="form-pratama"')
        self.assertIn('data-simpan-otomatis="draft"', html)
        self.assertNotIn("Konteks: sip_legalitas", html)  # komentar template tidak bocor ke halaman

    # --- simpan, hasil, PDF ---
    def test_simpan_otomatis_kembali_ke_formulir_tanpa_pesan(self):
        response = self.client.post(self.url(), self.payload(aksi="draft", otomatis="1",
                                                             **{dokumen.BUTIR_NPWP: "TIDAK"}))
        self.assertRedirects(response, self.url(), fetch_redirect_response=False)
        self.assertEqual(self.record().jawaban[dokumen.BUTIR_NPWP], "TIDAK")

    def test_alur_lengkap_dengan_dokumen_sampai_pdf_berlampiran(self):
        self.lengkapi_dokumen()
        response = self.client.post(self.url(), self.payload())
        self.assertRedirects(response, self.url("pratama:hasil"), fetch_redirect_response=False)
        self.assertTrue(self.record().selesai)
        hasil = self.client.get(self.url("pratama:hasil"))
        self.assertContains(hasil, "Dokumen pendukung")
        pdf = self.client.get(self.url("pratama:pdf"))
        self.assertEqual(pdf.status_code, 200)
        reader = PdfReader(io.BytesIO(pdf.content))
        teks = " ".join(p.extract_text() for p in reader.pages)
        self.assertIn("DAFTAR LAMPIRAN", teks)
        self.assertIn("REKAP SIP DOKTER", teks)
        self.assertIn("dr. Andi Fiktif", teks)
        lampiran = [o.title for o in reader.outline if hasattr(o, "title")]
        self.assertTrue(any("Surat Izin Operasional" in t for t in lampiran))
        self.assertTrue(any("NPWP" in t for t in lampiran))

    def test_pdf_ditolak_bila_ya_tidak_lagi_didukung_dokumen(self):
        self.lengkapi_dokumen()
        self.client.post(self.url(), self.payload())
        self.upload_izin()  # izin baru belum dikonfirmasi: Ya tersimpan tidak lagi didukung
        response = self.client.get(self.url("pratama:pdf"), follow=True)
        self.assertRedirects(response, self.url("pratama:hasil"))
        self.assertContains(response, "Surat Izin Operasional belum didukung dokumen")

    def test_tanpa_dokumen_pdf_tanpa_halaman_lampiran(self):
        self.client.post(self.url(), self.payload(**{kode: "TIDAK" for kode in DOKUMEN_LEGALITAS}))
        self.assertTrue(self.record().selesai)
        teks = " ".join(p.extract_text() for p in PdfReader(io.BytesIO(self.client.get(self.url("pratama:pdf")).content)).pages)
        self.assertNotIn("DAFTAR LAMPIRAN", teks)

    # --- akses ---
    def test_aksi_dokumen_ditolak_saat_pengisian_pratama_tidak_aktif_tetapi_unduh_tetap(self):
        self.upload_bukti(JenisDokumen.NPWP)
        npwp = Dokumen.objects.get(kredensial=self.k, jenis=JenisDokumen.NPWP)
        with override_settings(FORMULIR_PRATAMA_AKTIF=False):
            self.assertEqual(self.upload_bukti(JenisDokumen.BPJS_KETENAGAKERJAAN).status_code, 404)
            self.assertEqual(self.client.post(self.url("pratama:simpan_rekap_sip"), {"aksi": "simpan"}).status_code, 404)
            unduh = self.client.get(self.url("documents:unduh", npwp.pk))
            self.assertEqual(unduh.status_code, 200)
            unduh.close()  # FileResponse menahan file (Windows) sampai ditutup
        self.assertFalse(Dokumen.objects.filter(kredensial=self.k, jenis=JenisDokumen.BPJS_KETENAGAKERJAAN).exists())

    def test_rekap_pratama_dan_rs_terpisah(self):
        rs = self.buat_kredensial(self.buat_faskes("RS-UJI", "RS Fiktif", jenis_faskes=JenisFaskes.RUMAH_SAKIT))
        self.assertEqual(self.client.post(reverse("pratama:simpan_rekap_sip", args=[rs.pk]), {"aksi": "simpan"}).status_code,
                         404)
        self.post_rekap(**{"baru0-nama": "dr. Hana Fiktif", "baru0-jenis": katalog_sdm.DOKTER_UMUM})
        self.assertEqual(DokterRekapSIP.objects.filter(kredensial=rs).count(), 0)
        self.assertEqual(DokterRekapSIP.objects.filter(kredensial=self.k).count(), 1)
        self.assertTrue(katalog.ASPEK)  # katalog Pratama tidak berubah oleh rekap
