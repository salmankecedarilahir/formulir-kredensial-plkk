"""Template Excel Rekap SIP Dokter: unduh template, import, validasi, keamanan file, transaksi, dan alur sampai jumlah dokter.

Semua data FIKTIF dan dibuat di memori dari template yang sama dengan yang diunduh pengguna (apps/sdm/tests/excel_uji.py).
"""

import io
import time
from datetime import date, timedelta
from unittest import mock

from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.documents.models import Dokumen, JenisDokumen
from apps.documents.tests.fixtures import unggah
from apps.kredensial import legalitas
from apps.kredensial.models import Kredensial
from apps.sdm import excel_rekap, katalog, rekap
from apps.sdm.models import AspekSDM, DokterRekapSIP, SumberRekap

from .base import SDMTestMixin
from .excel_uji import (
    DOKTER_STANDAR,
    MIME_XLSX,
    dokter_sintetis,
    file_template,
    ganti_bagian_zip,
    isi_template,
    simpan,
    tambah_bagian_zip,
)

HARI_INI = timezone.localdate()


class TemplateTests(SimpleTestCase):
    def test_template_kosong_empat_kolom_dengan_format_dan_dropdown(self):
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(excel_rekap.buat_template()))
        self.assertEqual(wb.sheetnames[0], "Rekap SIP Dokter")
        ws = wb["Rekap SIP Dokter"]
        self.assertEqual([c.value for c in ws[1]], list(excel_rekap.HEADER))
        self.assertEqual(ws.max_column, 4)
        # Kosong: tidak ada contoh data dokter di bawah header.
        self.assertTrue(all(c.value is None for row in ws.iter_rows(min_row=2, max_row=ws.max_row) for c in row))
        self.assertEqual(ws["C2"].number_format, "@")
        self.assertEqual(ws[f"C{excel_rekap.BARIS_TEMPLATE + 1}"].number_format, "@")
        self.assertEqual(ws["D2"].number_format, "DD/MM/YYYY")
        self.assertEqual(ws.freeze_panes, "A2")
        validasi = {str(dv.sqref): dv for dv in ws.data_validations.dataValidation}
        jenis = validasi[f"B2:B{excel_rekap.BARIS_TEMPLATE + 1}"]
        self.assertEqual(jenis.type, "list")
        self.assertEqual(jenis.errorStyle, "warning")  # "Spesialis lain: <nama>" tetap dapat diketik
        daftar = wb["Daftar Jenis Dokter"]
        self.assertEqual(daftar.sheet_state, "hidden")
        isi = [c.value for c in daftar["A"] if c.value]
        self.assertEqual(tuple(isi), excel_rekap.label_jenis_excel())
        self.assertEqual(len(isi), 1 + len(katalog.SPESIALISASI_RESMI) + 2)
        self.assertIn("Spesialis telinga hidung tenggorokan-bedah kepala leher (THT-KL)", isi)
        self.assertIn(excel_rekap.TEKS_SPESIALIS_LAIN, isi)
        self.assertIn("Petunjuk", wb.sheetnames)
        self.assertNotIn("Nomor Urut", " ".join(str(c.value) for c in ws[1]))

    def test_template_tanpa_macro_atau_formula(self):
        import zipfile

        isi = excel_rekap.buat_template()
        nama = zipfile.ZipFile(io.BytesIO(isi)).namelist()
        self.assertFalse([n for n in nama if "vba" in n.lower() or n.lower().endswith(".bin")])
        excel_rekap.periksa_keamanan(unggah("t.xlsx", isi, MIME_XLSX))  # template lolos pemeriksaan keamanannya sendiri

    def test_setiap_pilihan_dropdown_dikenali_importer(self):
        for teks in excel_rekap.label_jenis_excel():
            if teks == excel_rekap.TEKS_SPESIALIS_LAIN:
                continue
            with self.subTest(teks=teks):
                self.assertEqual(excel_rekap.klasifikasi_jenis(teks)[3], "")
        # nilai yang sama dengan dropdown tabel website
        for nilai, label in rekap.PILIHAN_JENIS:
            if nilai and nilai != f"{rekap.AWALAN_SP}{katalog.SPESIALISASI_LAINNYA}":
                kategori, sp, _, galat = excel_rekap.klasifikasi_jenis(label)
                self.assertEqual(galat, "", label)
                self.assertEqual(rekap.nilai_jenis(DokterRekapSIP(kategori=kategori, spesialisasi=sp)), nilai)

    def test_spesialis_lain_dan_jenis_tidak_dikenal(self):
        self.assertEqual(excel_rekap.klasifikasi_jenis("Spesialis lain: Bedah Plastik Rekonstruksi")[:3],
                         (katalog.DOKTER_SPESIALIS, katalog.SPESIALISASI_LAINNYA, "Bedah Plastik Rekonstruksi"))
        self.assertEqual(excel_rekap.klasifikasi_jenis("spesialis lainnya - anak")[2], "Anak")
        for teks in ("Spesialis lain:", "Spesialis lain", "Spesialis lain: "):
            self.assertIn("tulis nama spesialisasinya", excel_rekap.klasifikasi_jenis(teks)[3])
        self.assertIn("termasuk 17 spesialisasi resmi", excel_rekap.klasifikasi_jenis("Spesialis lain: Mata")[3])
        self.assertIn("tidak dikenal", excel_rekap.klasifikasi_jenis("Perawat")[3])
        self.assertEqual(excel_rekap.klasifikasi_jenis("  DOKTER   UMUM ")[:2], (katalog.DOKTER_UMUM, ""))


class BacaExcelTests(SimpleTestCase):
    def baca(self, baris, **kwargs):
        return excel_rekap.baca(file_template(baris, **kwargs), tanggal_acuan=HARI_INI)

    def galat(self, baris, **kwargs):
        with self.assertRaises(excel_rekap.ImporExcelTidakValid) as ctx:
            self.baca(baris, **kwargs)
        return ctx.exception

    def test_satu_dokter(self):
        hasil = self.baca([DOKTER_STANDAR[0]])
        self.assertEqual(len(hasil), 1)
        b = hasil[0]
        self.assertEqual((b.baris, b.nama, b.nomor_sip, b.berlaku_sampai, b.kategori),
                         (2, "dr. Andi Fiktif", "446/0001/SIP/UJI/2024", date(2029, 6, 30), katalog.DOKTER_UMUM))

    def test_tanggal_excel_dan_teks_ddmmyyyy(self):
        hasil = self.baca([("dr. A", "Dokter umum", "1/A", date(2030, 1, 31)), ("dr. B", "Dokter umum", "1/B", "31/12/2029"),
                           ("dr. C", "Dokter umum", "1/C", "1/2/2030"), ("dr. D", "Dokter umum", "1/D", 47484)])
        self.assertEqual([b.berlaku_sampai for b in hasil],
                         [date(2030, 1, 31), date(2029, 12, 31), date(2030, 2, 1), date(2030, 1, 1)])

    def test_nomor_sip_teks_nol_di_depan_dan_karakter_khusus_tetap(self):
        hasil = self.baca([("dr. A", "Dokter umum", "007/SIP-RS.01/DINKES/2025", "31/12/2029"),
                           ("dr. B", "Dokter umum", "000123", "31/12/2029")])
        self.assertEqual([b.nomor_sip for b in hasil], ["007/SIP-RS.01/DINKES/2025", "000123"])
        self.assertEqual(hasil[1].catatan, [])

    def test_nomor_sip_angka_diberi_catatan(self):
        hasil = self.baca([("dr. A", "Dokter umum", 123, "31/12/2029")])
        self.assertEqual(hasil[0].nomor_sip, "123")
        self.assertIn("periksa angka nol di depan", hasil[0].catatan[0])

    def test_baris_kosong_diabaikan_nomor_baris_asal_dipertahankan(self):
        baris = [DOKTER_STANDAR[0], (None, None, None, None), ("  ", "", " ", None), DOKTER_STANDAR[1]]
        hasil = self.baca(baris)
        self.assertEqual([b.baris for b in hasil], [2, 5])

    def test_kolom_wajib_dan_tanggal_tidak_valid_dilaporkan_per_baris(self):
        exc = self.galat([
            ("", "Dokter umum", "1/A", "31/12/2029"),
            ("dr. B", "", "1/B", "31/12/2029"),
            ("dr. C", "Dokter umum", "", "31/12/2029"),
            ("dr. D", "Dokter umum", "1/D", None),
            ("dr. E", "Dokter umum", "1/E", "31/02/2029"),
            ("dr. F", "Dokter umum", "1/F", "2029-12-31"),
            ("dr. G", "Dokter umum", "1/G", "besok"),
            ("dr. H", "Perawat gigi", "1/H", "31/12/2029"),
        ])
        self.assertEqual(exc.total, 8)
        teks = "\n".join(exc.kesalahan)
        for nomor, pesan in ((2, "Nama Dokter wajib"), (3, "Jenis Dokter wajib"), (4, "Nomor SIP wajib"),
                             (5, "Berlaku Sampai wajib"), (6, "bukan tanggal yang valid"), (7, "bukan tanggal DD/MM/YYYY"),
                             (8, "bukan tanggal DD/MM/YYYY"), (9, "tidak dikenal")):
            self.assertIn(f"Baris {nomor}: ", teks)
            self.assertRegex(teks, rf"Baris {nomor}: .*{pesan}")

    def test_nomor_sip_duplikat_dalam_file(self):
        exc = self.galat([("dr. A", "Dokter umum", "446/1/SIP", "31/12/2029"),
                          ("dr. B", "Dokter umum", "446/2/SIP", "31/12/2029"),
                          ("dr. C", "Dokter umum", " 446/1/sip ", "31/12/2029")])
        self.assertEqual(exc.kesalahan, ["Baris 4: Nomor SIP sama dengan baris 2 (duplikat dalam file)."])

    def test_sip_kedaluwarsa_diterima_dan_ditandai(self):
        kemarin = HARI_INI - timedelta(days=1)
        hasil = self.baca([("dr. A", "Dokter umum", "1/A", kemarin), ("dr. B", "Dokter umum", "1/B", HARI_INI)])
        self.assertIn("SIP kedaluwarsa", hasil[0].catatan[0])
        self.assertEqual(hasil[1].catatan, [])  # berlaku sampai hari ini = masih berlaku

    def test_spesialis_lain_tanpa_kolom_kelima(self):
        hasil = self.baca([("dr. A, Sp.A", "Spesialis lain: Anak", "1/A", "31/12/2029")])
        self.assertEqual((hasil[0].kategori, hasil[0].spesialisasi, hasil[0].spesialisasi_lainnya),
                         (katalog.DOKTER_SPESIALIS, katalog.SPESIALISASI_LAINNYA, "Anak"))

    def test_header_tidak_sesuai_ditolak(self):
        from openpyxl import Workbook

        for header in (["Nama", "Nomor SIP", "Berlaku Sampai", "Spesialisasi"],
                       ["No", "Nama Dokter", "Jenis Dokter", "Nomor SIP", "Berlaku Sampai"],
                       [*excel_rekap.HEADER, "Keterangan"]):
            wb = Workbook()
            wb.active.append(header)
            wb.active.append(["dr. A", "Dokter umum", "1/A", "31/12/2029"])
            with self.subTest(header=header), self.assertRaisesMessage(excel_rekap.SDMError, "Format file tidak sesuai template"):
                excel_rekap.baca(unggah("x.xlsx", simpan(wb), MIME_XLSX))

    def test_isian_di_luar_kolom_d_ditolak(self):
        wb = isi_template([DOKTER_STANDAR[0]])
        wb["Rekap SIP Dokter"]["E2"] = "catatan"
        with self.assertRaises(excel_rekap.ImporExcelTidakValid) as ctx:
            excel_rekap.baca(unggah("x.xlsx", simpan(wb), MIME_XLSX))
        self.assertIn("di luar kolom A-D", ctx.exception.kesalahan[0])

    def test_formula_ditolak(self):
        wb = isi_template([("dr. A", "Dokter umum", "1/A", "31/12/2029")])
        wb["Rekap SIP Dokter"]["A3"] = '=HYPERLINK("http://contoh.invalid","klik")'
        wb["Rekap SIP Dokter"]["B3"] = "Dokter umum"
        with self.assertRaises(excel_rekap.ImporExcelTidakValid) as ctx:
            excel_rekap.baca(unggah("x.xlsx", simpan(wb), MIME_XLSX))
        self.assertIn("Baris 3: berisi rumus", ctx.exception.kesalahan[0])

    def test_file_kosong_tanpa_dokter(self):
        with self.assertRaisesMessage(excel_rekap.SDMError, "tidak berisi data dokter"):
            self.baca([])

    def test_seribu_dokter_cepat(self):
        data = dokter_sintetis(1000)
        berkas = file_template(data)
        mulai = time.monotonic()
        hasil = excel_rekap.baca(berkas, tanggal_acuan=HARI_INI)
        self.assertEqual(len(hasil), 1000)
        self.assertLess(time.monotonic() - mulai, 15)
        self.assertEqual(hasil[0].nomor_sip, "000001/SIP/UJI/2021")

    def test_batas_jumlah_dokter(self):
        with mock.patch.object(excel_rekap, "MAKS_DOKTER", 5):
            with self.assertRaisesMessage(excel_rekap.SDMError, "lebih dari 5 dokter"):
                self.baca(dokter_sintetis(6))


class KeamananFileTests(SimpleTestCase):
    def tolak(self, isi, pesan):
        with self.assertRaisesMessage(excel_rekap.SDMError, pesan):
            excel_rekap.periksa_keamanan(unggah("x.xlsx", isi, MIME_XLSX))

    def test_macro_activex_ole_tautan_dan_koneksi_ditolak(self):
        dasar = simpan(isi_template([DOKTER_STANDAR[0]]))
        for bagian, pesan in (("xl/vbaProject.bin", "macro"), ("xl/activeX/activeX1.xml", "ActiveX"),
                              ("xl/embeddings/oleObject1.bin", "objek tertanam"),
                              ("xl/externalLinks/externalLink1.xml", "tautan ke file lain"),
                              ("xl/connections.xml", "koneksi data"), ("xl/macrosheets/sheet1.xml", "macro Excel 4.0")):
            with self.subTest(bagian=bagian):
                self.tolak(tambah_bagian_zip(dasar, {bagian: b"<x/>"}), pesan)

    def test_content_type_macro_ditolak(self):
        dasar = simpan(isi_template([DOKTER_STANDAR[0]]))
        isi = ganti_bagian_zip(dasar, "[Content_Types].xml",
                               lambda d: d.replace(b"spreadsheetml.sheet.main+xml", b"sheet.macroEnabled.main+xml"))
        self.tolak(isi, "macro")

    def test_dtd_entity_xml_ditolak(self):
        dasar = simpan(isi_template([DOKTER_STANDAR[0]]))
        bom = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;</x>'
        self.tolak(ganti_bagian_zip(dasar, "xl/workbook.xml", lambda d: bom), "struktur XML tidak wajar")

    def test_file_rusak_dan_terlalu_besar(self):
        self.tolak(b"PK\x03\x04bukan-zip", "rusak")
        berkas = unggah("x.xlsx", simpan(isi_template([DOKTER_STANDAR[0]])), MIME_XLSX)
        berkas.size = excel_rekap.UKURAN_MAKS_BYTE + 1
        with self.assertRaisesMessage(excel_rekap.SDMError, "melebihi batas"):
            excel_rekap.periksa_keamanan(berkas)

    def test_terlalu_banyak_bagian_zip(self):
        dasar = simpan(isi_template([DOKTER_STANDAR[0]]))
        self.tolak(tambah_bagian_zip(dasar, {f"docProps/x{i}.xml": b"<x/>" for i in range(excel_rekap.MAKS_ENTRI_ZIP)}),
                   "terlalu banyak bagian")


class ImporExcelTestBase(SDMTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)

    def segar(self):
        return Kredensial.objects.get(pk=self.kredensial.pk)

    def baris(self):
        return list(DokterRekapSIP.objects.filter(kredensial=self.kredensial).order_by("pk"))

    def upload(self, berkas, mode=None, follow=True):
        data = {"rekap-berkas": berkas}
        if mode:
            data["rekap-mode_impor"] = mode
        return self.client.post(reverse("sdm:upload_rekap_sip", args=[self.kredensial.pk]), data, follow=follow)

    def rekap_dokumen(self):
        return Dokumen.objects.filter(kredensial=self.kredensial, jenis=JenisDokumen.REKAP_SIP_DOKTER)


class UnduhTemplateViewTests(ImporExcelTestBase):
    def test_unduh_template(self):
        response = self.client.get(reverse("sdm:template_rekap_sip", args=[self.kredensial.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], MIME_XLSX)
        self.assertEqual(response["Content-Disposition"], 'attachment; filename="Template_Rekap_SIP_Dokter.xlsx"')
        self.assertEqual(response["Cache-Control"], "no-store, private")
        self.assertTrue(response.content.startswith(b"PK\x03\x04"))

    def test_kredensial_tidak_ada_404(self):
        self.assertEqual(self.client.get(reverse("sdm:template_rekap_sip", args=[999999])).status_code, 404)

    def test_halaman_sdm_menampilkan_tombol_template_dan_upload_excel(self):
        response = self.client.get(reverse("sdm:sdm", args=[self.kredensial.pk]))
        self.assertContains(response, "Download Template Excel")
        self.assertContains(response, reverse("sdm:template_rekap_sip", args=[self.kredensial.pk]))
        self.assertContains(response, "Upload Excel Rekap SIP Dokter")
        self.assertNotContains(response, "SIP terbaca")
        self.assertNotContains(response, "mode_impor")  # pilihan tambah/ganti hanya bila tabel sudah berisi


class ImporExcelViewTests(ImporExcelTestBase):
    def test_import_mengisi_tabel_dengan_sumber_baris_excel(self):
        response = self.upload(file_template())
        self.assertContains(response, "File rekap-sip.xlsx diimpor: 3 dokter (baris Excel 2-4).")
        self.assertContains(response, "1 SIP sudah kedaluwarsa")
        self.assertContains(response, "Import Excel bukan verifikasi keaslian SIP")
        baris = self.baris()
        self.assertEqual([b.sumber for b in baris], [SumberRekap.EXCEL] * 3)
        self.assertEqual([b.halaman for b in baris], [2, 3, 4])
        dok = self.rekap_dokumen().get()
        self.assertEqual({b.dokumen_id for b in baris}, {dok.pk})
        self.assertEqual((baris[1].kategori, baris[1].spesialisasi), (katalog.DOKTER_SPESIALIS, "PENYAKIT_DALAM"))
        self.assertEqual(baris[2].kategori, katalog.DOKTER_LAINNYA)
        self.assertContains(response, "Excel baris 2")
        self.assertContains(response, "Excel baris 4")
        self.assertContains(response, "rekap-sip.xlsx")
        self.assertContains(response, "SIP kedaluwarsa (berlaku sampai 01/01/2020).")
        self.assertContains(response, "Jumlah dokter per jenis / spesialisasi")
        # Belum dikonfirmasi: import bukan verifikasi.
        self.assertIsNone(AspekSDM.objects.get(kredensial=self.kredensial).rekap_dikonfirmasi_pada)
        self.assertFalse(legalitas.evaluasi_sip(self.segar()).dasar_ya)

    def test_kesalahan_ditampilkan_dengan_nomor_baris_dan_tidak_menyimpan(self):
        response = self.upload(file_template([DOKTER_STANDAR[0], ("dr. X", "Spesialis jantung", "9/X", "31/13/2029")]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Tidak ada data yang disimpan")
        self.assertContains(response, "Baris 3: Jenis Dokter &quot;Spesialis jantung&quot; tidak dikenal.")
        self.assertContains(response, "bukan tanggal yang valid")
        self.assertEqual(self.baris(), [])
        self.assertFalse(self.rekap_dokumen().exists())

    def test_file_bukan_template_dan_file_berbahaya_ditolak(self):
        dasar = simpan(isi_template([DOKTER_STANDAR[0]]))
        for berkas, pesan in (
            (unggah("rusak.xlsx", b"PK\x03\x04rusak", MIME_XLSX), "rusak"),
            (unggah("macro.xlsx", tambah_bagian_zip(dasar, {"xl/vbaProject.bin": b"\x00" * 64}), MIME_XLSX), "macro"),
            (unggah("rekap.xlsm", dasar, MIME_XLSX), "Format file tidak didukung"),
            (unggah("palsu.xlsx", b"%PDF-1.4 bukan excel", MIME_XLSX), "Isi file tidak sesuai"),
        ):
            with self.subTest(pesan=pesan):
                response = self.upload(berkas)
                self.assertContains(response, pesan)
        self.assertEqual(self.baris(), [])
        self.assertFalse(self.rekap_dokumen().exists())

    def test_import_ulang_file_sama_ditolak(self):
        isi = simpan(isi_template(DOKTER_STANDAR))
        self.upload(unggah("a.xlsx", isi, MIME_XLSX))
        for mode in (None, rekap.MODE_TAMBAH, rekap.MODE_GANTI):
            with self.subTest(mode=mode):
                response = self.upload(unggah("a-lagi.xlsx", isi, MIME_XLSX), mode=mode)
                self.assertContains(response, "sudah diimpor")
        self.assertEqual(len(self.baris()), 3)
        self.assertEqual(self.rekap_dokumen().count(), 1)

    def test_tabel_berisi_wajib_pilih_tambah_atau_ganti(self):
        self.upload(file_template())
        lama = [b.pk for b in self.baris()]
        baru = file_template([("dr. Dewi Fiktif", "Dokter umum", "446/0009/SIP/UJI", "31/12/2030")], nama="b.xlsx")
        response = self.upload(baru)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "sudah berisi 3 baris")
        self.assertContains(response, "Belum ada data yang diubah")
        self.assertContains(response, 'name="rekap-mode_impor"')
        self.assertEqual([b.pk for b in self.baris()], lama)
        self.assertEqual(self.rekap_dokumen().count(), 1)

    def test_mode_tambah_mempertahankan_baris_dan_tolak_duplikat_dengan_tabel(self):
        self.upload(file_template())
        response = self.upload(file_template([("dr. Dewi Fiktif", "Dokter umum", "446/0009/SIP/UJI", "31/12/2030")],
                                             nama="b.xlsx"), mode=rekap.MODE_TAMBAH)
        self.assertContains(response, "diimpor: 1 dokter")
        self.assertEqual(len(self.baris()), 4)
        response = self.upload(file_template([("dr. Lain", "Dokter umum", "446/0001/SIP/UJI/2024", "31/12/2030")],
                                             nama="c.xlsx"), mode=rekap.MODE_TAMBAH)
        self.assertContains(response, "Baris 2: Nomor SIP sudah ada di tabel rekap (dr. Andi Fiktif).")
        self.assertEqual(len(self.baris()), 4)

    def test_mode_ganti_mengganti_seluruh_baris_termasuk_hasil_ocr_lama_tetapi_bukan_hasil_ekstraksi(self):
        from apps.documents.models import HasilEkstraksi

        sip = Dokumen.objects.create(kredensial=self.kredensial, jenis=JenisDokumen.SIP, file="dokumen/sip/x.pdf",
                                     nama_file_asli="sip-lama.pdf", tipe_file="PDF", ukuran_byte=1, sha256="0" * 64,
                                     diupload_pada=timezone.now())
        hasil = HasilEkstraksi.objects.create(dokumen=sip, status="BERHASIL", metode="TEXT_LAYER_PDF",
                                              parser=rekap.PARSER_HALAMAN, field_terparsing={"total": 1, "halaman": []})
        DokterRekapSIP.objects.create(kredensial=self.kredensial, dokumen=sip, halaman=1, sumber=SumberRekap.SIP,
                                      nama="dr. OCR Lama", nomor_sip="1/OCR", kategori=katalog.DOKTER_UMUM)
        DokterRekapSIP.objects.create(kredensial=self.kredensial, sumber=SumberRekap.MANUAL, nama="dr. Manual",
                                      nomor_sip="2/MAN", kategori=katalog.DOKTER_UMUM)
        response = self.upload(file_template(), mode=rekap.MODE_GANTI)
        self.assertContains(response, "diimpor: 3 dokter")
        self.assertEqual([b.sumber for b in self.baris()], [SumberRekap.EXCEL] * 3)
        self.assertTrue(HasilEkstraksi.objects.filter(pk=hasil.pk).exists())
        self.assertTrue(Dokumen.objects.filter(pk=sip.pk).exists())

    def test_import_mengosongkan_konfirmasi(self):
        self.upload(file_template())
        rekap.konfirmasi(self.segar(), oleh=self.admin)
        self.assertIsNotNone(AspekSDM.objects.get(kredensial=self.kredensial).rekap_dikonfirmasi_pada)
        self.upload(file_template([("dr. Dewi Fiktif", "Dokter umum", "446/0009/SIP/UJI", "31/12/2030")], nama="b.xlsx"),
                    mode=rekap.MODE_TAMBAH)
        self.assertIsNone(AspekSDM.objects.get(kredensial=self.kredensial).rekap_dikonfirmasi_pada)

    def test_kegagalan_di_tengah_transaksi_tidak_merusak_data_dan_tidak_meninggalkan_file(self):
        self.upload(file_template())
        sebelum = [(b.pk, b.nama) for b in self.baris()]
        dokumen_sebelum = list(self.rekap_dokumen().values_list("pk", "is_current"))
        disimpan = []
        from apps.documents import services as dokumen_services

        asli = dokumen_services.upload_dokumen

        def upload_catat(**kwargs):
            dok = asli(**kwargs)
            disimpan.append(dok.file.name)
            return dok

        with mock.patch.object(dokumen_services, "upload_dokumen", side_effect=upload_catat), \
             mock.patch.object(DokterRekapSIP.objects, "bulk_create", side_effect=RuntimeError("gagal uji")):
            with self.assertRaises(RuntimeError):
                rekap.impor_excel(self.segar(), file_template(dokter_sintetis(5), nama="b.xlsx"), mode=rekap.MODE_GANTI,
                                  oleh=self.admin)
        self.assertEqual([(b.pk, b.nama) for b in self.baris()], sebelum)
        self.assertEqual(list(self.rekap_dokumen().values_list("pk", "is_current")), dokumen_sebelum)
        from apps.documents.storage import penyimpanan_dokumen

        self.assertEqual(len(disimpan), 1)
        self.assertFalse(penyimpanan_dokumen().exists(disimpan[0]))

    def test_seratus_lima_ratus_dan_seribu_dokter(self):
        for jumlah in (50, 100, 500, 1000):
            with self.subTest(jumlah=jumlah):
                DokterRekapSIP.objects.filter(kredensial=self.kredensial).delete()
                berkas = file_template(dokter_sintetis(jumlah, awal=jumlah * 10), nama=f"rekap-{jumlah}.xlsx")
                with CaptureQueriesContext(connection) as q:
                    dokumen, data, ringkas = rekap.impor_excel(self.segar(), berkas, oleh=self.admin)
                self.assertEqual(len(data), jumlah)
                self.assertEqual(DokterRekapSIP.objects.filter(kredensial=self.kredensial).count(), jumlah)
                self.assertEqual(ringkas["jumlah"], jumlah)
                self.assertLess(len(q.captured_queries), 60)  # bulk insert, bukan satu query per dokter
        response = self.client.get(reverse("sdm:sdm", args=[self.kredensial.pk]))
        self.assertContains(response, "Excel baris 1001")

    def test_alur_import_konfirmasi_jumlah_dokter_dan_legalitas(self):
        data = [("dr. Andi Fiktif", "Dokter umum", "446/1/SIP", "31/12/2030"),
                ("dr. Budi Fiktif", "Dokter umum", "446/2/SIP", "31/12/2030"),
                ("dr. Cici Fiktif, Sp.PD", "Spesialis penyakit dalam", "446/3/SIP", "31/12/2030"),
                ("dr. Dodi Fiktif, Sp.M", "Spesialis mata", "446/4/SIP", "31/12/2030"),
                ("dr. Eko Fiktif, Sp.A", "Spesialis lain: Anak", "446/5/SIP", "31/12/2030"),
                ("dr. Fani Fiktif", "Dokter umum", "446/6/SIP", "01/01/2021")]
        self.upload(file_template(data))
        response = self.client.post(reverse("sdm:simpan_rekap_sip", args=[self.kredensial.pk]), {"aksi": "konfirmasi", **{
            k: v for b in self.baris() for k, v in {
                f"r{b.pk}-nama": b.nama, f"r{b.pk}-jenis": rekap.nilai_jenis(b), f"r{b.pk}-nomor_sip": b.nomor_sip,
                f"r{b.pk}-spesialisasi_lainnya": b.spesialisasi_lainnya,
                f"r{b.pk}-berlaku_sampai": b.berlaku_sampai.isoformat()}.items()}})
        self.assertRedirects(response, reverse("sdm:sdm", args=[self.kredensial.pk]) + "#jumlah-dokter",
                             fetch_redirect_response=False)
        aspek = AspekSDM.objects.get(kredensial=self.kredensial)
        self.assertEqual(aspek.jumlah_dokter_umum, 3)
        self.assertEqual((aspek.jumlah_penyakit_dalam, aspek.jumlah_mata), (1, 1))
        self.assertEqual(sum(aspek.jumlah().values()), 5)  # spesialis lain tidak dihitung pada 17 kategori resmi
        self.assertTrue(legalitas.evaluasi_sip(self.segar()).dasar_ya)
        self.assertEqual([b.spesialisasi_lainnya for b in self.baris() if b.spesialisasi == "LAINNYA"], ["Anak"])

    def test_petugas_tetap_dapat_edit_tambah_hapus_setelah_import(self):
        self.upload(file_template())
        b1, b2, b3 = self.baris()
        isian = {f"r{b.pk}-{k}": v for b in (b1, b2, b3) for k, v in {
            "nama": b.nama, "jenis": rekap.nilai_jenis(b), "nomor_sip": b.nomor_sip,
            "berlaku_sampai": b.berlaku_sampai.isoformat()}.items()}
        isian.update({f"r{b1.pk}-nama": "dr. Andi Fiktif Koreksi", f"r{b3.pk}-hapus": "on",
                      "baru0-nama": "dr. Manual Fiktif", "baru0-jenis": "DOKTER_UMUM", "baru0-nomor_sip": "446/9/SIP"})
        self.client.post(reverse("sdm:simpan_rekap_sip", args=[self.kredensial.pk]), {"aksi": "simpan", **isian})
        self.assertEqual([(b.nama, b.sumber) for b in self.baris()],
                         [("dr. Andi Fiktif Koreksi", SumberRekap.EXCEL), ("dr. Budi Contoh, Sp.PD", SumberRekap.EXCEL),
                          ("dr. Manual Fiktif", SumberRekap.MANUAL)])
        self.assertEqual(self.baris()[0].halaman, 2)  # sumber baris Excel tetap tercatat setelah koreksi
