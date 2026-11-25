"""Legalitas RS butir 6 ("jenis rumah sakit umum atau khusus"): lampiran Panduan Praktik Klinis (PPK).

Jawaban Ya menampilkan kolom upload (mekanisme NPWP: upload, ganti, lihat/download; tanpa OCR); Tidak menyembunyikannya
tanpa menghapus dokumen. Jawaban Ya wajib didukung file saat lengkap. Data FIKTIF.
"""

import re
from unittest import skipUnless

from django.conf import settings
from django.test import TestCase
from django.urls import reverse

from apps.documents import services as dokumen_services
from apps.documents.models import SLUG_BUKTI, Dokumen, HasilEkstraksi, JenisDokumen, StatusProses
from apps.documents.storage import penyimpanan_dokumen
from apps.documents.tests.fixtures import unggah, unggah_pdf
from apps.export_pdf import lampiran
from apps.export_pdf.tests.base import TEMPLATE, TEMPLATE_ADA, ExportTestBase
from apps.kredensial import legalitas
from apps.kredensial.models import ITEM_LEGALITAS, JawabanLegalitas, Kredensial
from apps.sdm.tests.base import SDMTestMixin

BUTIR = legalitas.BUTIR_JENIS_RS
JENIS = JenisDokumen.PANDUAN_PRAKTIK_KLINIS
SLUG = "panduan-praktik-klinis"
YA, TIDAK = JawabanLegalitas.YA, JawabanLegalitas.TIDAK


def jawaban(**ubah):
    data = {nama: TIDAK for nama in ITEM_LEGALITAS}
    data.update(ubah)
    return data


class PpkTestBase(SDMTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)
        self.url_legalitas = reverse("kredensial:legalitas", args=[self.kredensial.pk])
        self.url_upload = reverse("documents:upload_bukti", args=[self.kredensial.pk, SLUG])

    def segar(self):
        return Kredensial.objects.get(pk=self.kredensial.pk)

    def simpan_jawaban(self, nilai, **ubah):
        legalitas.simpan_legalitas(self.segar(), jawaban(**{BUTIR: nilai}, **ubah), oleh=self.admin, lengkap=False)

    def upload(self, nama="ppk.pdf", isi="PPK UJI", **kwargs):
        return self.client.post(self.url_upload, {"berkas": unggah_pdf(nama, isi)}, **kwargs)

    def dokumen(self, **filter_):
        return Dokumen.objects.filter(kredensial=self.kredensial, jenis=JENIS, **filter_)

    def blok(self):
        """Tag pembuka blok upload PPK pada halaman Legalitas."""
        html = self.client.get(self.url_legalitas).content.decode()
        cocok = re.search(r'<div class="bukti" id="bukti-panduan-praktik-klinis"[^>]*>', html)
        self.assertIsNotNone(cocok, "blok upload PPK tidak ada di halaman")
        return cocok.group(0), html


class TampilSembunyiTests(PpkTestBase):
    def test_blok_ada_hanya_pada_butir_6_dan_mengikuti_pilihan_ya_tidak(self):
        self.simpan_jawaban(YA)
        tag, html = self.blok()
        self.assertNotIn(" hidden", tag)
        self.assertIn('data-bukti-untuk="legalitas-jenis_rumah_sakit_umum_atau_khusus"', tag)
        self.assertIn("data-bukti-ikut-jawaban", tag)
        self.assertIn("data-bukti-wajib", tag)
        self.assertRegex(html, r'Upload Panduan Praktik Klinis.*?<span[^>]*>\*</span>')
        self.assertContains(self.client.get(self.url_legalitas), "Upload Panduan Praktik Klinis")
        self.simpan_jawaban(TIDAK)
        tag, _ = self.blok()
        self.assertIn(" hidden", tag)

    def test_belum_dijawab_tersembunyi(self):
        tag, _ = self.blok()
        self.assertIn(" hidden", tag)

    def test_butir_lain_tidak_mendapat_kolom_ppk(self):
        html = self.client.get(self.url_legalitas).content.decode()
        self.assertEqual(len(re.findall(r'id="bukti-panduan-praktik-klinis"', html)), 1)
        self.assertEqual(len(re.findall(r'id="form-bukti-panduan-praktik-klinis"', html)), 1)
        bagian = html.split('id="butir-6"')[1].split('id="butir-7"')[0]
        self.assertIn("bukti-panduan-praktik-klinis", bagian)
        self.assertNotIn("bukti-panduan-praktik-klinis", html.split('id="butir-6"')[0])

    def test_tidak_menyembunyikan_tanpa_menghapus_dokumen_dan_ya_lagi_menampilkannya(self):
        self.simpan_jawaban(YA)
        self.upload()
        dok = self.dokumen().get()
        self.simpan_jawaban(TIDAK)
        tag, html = self.blok()
        self.assertIn(" hidden", tag)  # walaupun file sudah ada (NPWP tetap terlihat; PPK mengikuti jawaban)
        self.assertEqual(self.dokumen(is_current=True).get().pk, dok.pk)
        self.assertTrue(penyimpanan_dokumen().exists(dok.file.name))
        self.simpan_jawaban(YA)
        tag, html = self.blok()
        self.assertNotIn(" hidden", tag)
        self.assertIn("ppk.pdf", html)
        self.assertIn(reverse("documents:unduh", args=[self.kredensial.pk, dok.pk]), html)

    def test_post_halaman_dengan_tidak_tidak_menghapus_dokumen(self):
        self.simpan_jawaban(YA)
        self.upload()
        self.client.post(self.url_legalitas, {"aksi": "simpan_draft", "otomatis": "1",
                                              **{f"legalitas-{n}": TIDAK for n in ITEM_LEGALITAS}})
        self.assertEqual(self.segar().aspek_legalitas.jenis_rumah_sakit_umum_atau_khusus, TIDAK)
        self.assertEqual(self.dokumen(is_current=True).count(), 1)

    def test_tampilan_pada_post_dengan_galat_mengikuti_isian_yang_dikirim(self):
        """Form terikat: blok mengikuti Ya/Tidak yang dikirim, bukan jawaban tersimpan."""
        self.simpan_jawaban(TIDAK)
        response = self.client.post(self.url_legalitas, {"aksi": "simpan", **{f"legalitas-{n}": "" for n in ITEM_LEGALITAS},
                                                         f"legalitas-{BUTIR}": YA})
        self.assertEqual(response.status_code, 200)
        tag = re.search(r'<div class="bukti" id="bukti-panduan-praktik-klinis"[^>]*>', response.content.decode()).group(0)
        self.assertNotIn(" hidden", tag)


class UploadTests(PpkTestBase):
    def test_upload_lampiran_tanpa_ocr_tersimpan_privat_dan_tercatat_di_database(self):
        self.simpan_jawaban(YA)
        isi = unggah_pdf("ppk.pdf", "PANDUAN PRAKTIK KLINIS FIKTIF")
        response = self.client.post(self.url_upload, {"berkas": isi}, follow=True)
        self.assertEqual(response.redirect_chain, [(f"{self.url_legalitas}#bukti-{SLUG}", 302)])
        self.assertContains(response, "File Panduan Praktik Klinis berhasil diupload.")
        dok = self.dokumen().get()
        self.assertTrue(dok.is_current)
        self.assertEqual((dok.nama_file_asli, dok.tipe_file), ("ppk.pdf", "PDF"))
        self.assertRegex(dok.sha256, r"^[0-9a-f]{64}$")
        self.assertGreater(dok.ukuran_byte, 0)
        self.assertEqual(dok.status_proses, StatusProses.UPLOADED)  # tanpa OCR / ekstraksi
        self.assertFalse(HasilEkstraksi.objects.filter(dokumen=dok).exists())
        # Private storage: subfolder khusus, nama internal acak, tanpa URL publik.
        self.assertRegex(dok.file.name, r"^legalitas/panduan_praktik_klinis/[0-9a-f]{32}\.pdf$")
        self.assertTrue(penyimpanan_dokumen().exists(dok.file.name))
        with self.assertRaises(NotImplementedError):
            penyimpanan_dokumen().url(dok.file.name)
        self.assertEqual(self.client.get(f"{settings.MEDIA_URL}{dok.file.name}").status_code, 404)
        # Tampil di halaman dengan tombol Ganti file (mekanisme sama dengan NPWP).
        self.assertContains(response, "Ganti file")
        self.assertContains(response, "ppk.pdf")

    def test_format_ditolak_dan_tidak_menyimpan(self):
        for nama, isi in (("ppk.docx", b"PK\x03\x04palsu"), ("ppk.exe", b"MZ"), ("ppk.pdf", b"bukan pdf"), ("ppk.pdf", b"")):
            with self.subTest(nama=nama, ukuran=len(isi)):
                response = self.client.post(self.url_upload, {"berkas": unggah(nama, isi)}, follow=True)
                self.assertContains(response, "belum diupload")
        self.assertFalse(self.dokumen().exists())

    def test_jpg_dan_png_diterima(self):
        from apps.documents.tests.fixtures import gambar

        for nama, tipe, isi in (("ppk.jpg", "JPEG", gambar("JPEG")), ("ppk.png", "PNG", gambar("PNG"))):
            with self.subTest(nama=nama):
                self.client.post(self.url_upload, {"berkas": unggah(nama, isi)})
                self.assertEqual(self.dokumen(is_current=True).get().tipe_file, tipe)

    def test_ganti_file_menggantikan_current_dan_menyimpan_file_lama(self):
        self.upload("lama.pdf", "PPK LAMA")
        lama = self.dokumen().get()
        self.upload("baru.pdf", "PPK BARU")
        baru = self.dokumen(is_current=True).get()
        self.assertEqual(baru.nama_file_asli, "baru.pdf")
        self.assertEqual(baru.menggantikan_id, lama.pk)
        lama.refresh_from_db()
        self.assertFalse(lama.is_current)
        self.assertTrue(penyimpanan_dokumen().exists(lama.file.name))  # riwayat tidak dihapus
        self.assertEqual(self.dokumen().count(), 2)

    def test_lihat_dan_download_lewat_view_unduh(self):
        self.upload("ppk.pdf", "PPK UJI")
        dok = self.dokumen().get()
        response = self.client.get(reverse("documents:unduh", args=[self.kredensial.pk, dok.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertEqual(response["Cache-Control"], "no-store, private")
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertTrue(b"".join(response.streaming_content).startswith(b"%PDF"))
        response.close()

    def test_dokumen_kredensial_lain_tidak_dapat_diunduh_lewat_url_kredensial_ini(self):
        self.upload("ppk.pdf", "PPK UJI")
        dok = self.dokumen().get()
        lain = self.buat_kredensial(self.buat_faskes("K777", "RS Lain Fiktif"))
        self.assertEqual(self.client.get(reverse("documents:unduh", args=[lain.pk, dok.pk])).status_code, 404)

    def test_upload_menandai_data_berubah_pada_kredensial_yang_sudah_punya_dokumen_akhir(self):
        from apps.kredensial.models import StatusKredensial

        Kredensial.objects.filter(pk=self.kredensial.pk).update(status=StatusKredensial.WAITING_SIGNED_DOCUMENT)
        self.upload()
        self.assertEqual(self.segar().status, StatusKredensial.IN_PROGRESS)

    def test_kredensial_terkunci_menolak_upload(self):
        from apps.kredensial.models import StatusKredensial

        Kredensial.objects.filter(pk=self.kredensial.pk).update(status=StatusKredensial.READY_FOR_EXPORT)
        self.upload()
        self.assertFalse(self.dokumen().exists())

    def test_slug_tidak_dikenal_404(self):
        self.assertEqual(self.client.post(reverse("documents:upload_bukti", args=[self.kredensial.pk, "ppk"]),
                                          {"berkas": unggah_pdf()}).status_code, 404)


class AturanTests(PpkTestBase):
    def test_ya_wajib_file_saat_lengkap_tetapi_draft_diperbolehkan(self):
        self.assertIn(BUTIR, legalitas.validasi_jawaban(jawaban(**{BUTIR: YA}), self.segar(), lengkap=True))
        self.assertEqual(legalitas.validasi_jawaban(jawaban(**{BUTIR: YA}), self.segar(), lengkap=False), {})
        self.upload()
        self.assertEqual(legalitas.validasi_jawaban(jawaban(**{BUTIR: YA}), self.segar(), lengkap=True), {})

    def test_jawaban_ya_tanpa_file_ditandai_belum_didukung(self):
        self.simpan_jawaban(YA)
        self.assertIn(BUTIR, legalitas.masalah_jawaban_tersimpan(self.segar()))
        self.assertContains(self.client.get(self.url_legalitas), "Jawaban Ya")

    def test_submit_lengkap_ditolak_draft_diterima(self):
        data = {f"legalitas-{n}": v for n, v in jawaban(**{BUTIR: YA}).items()}
        response = self.client.post(self.url_legalitas, {"aksi": "simpan_lanjut", **data})
        self.assertContains(response, "Jawaban Ya memerlukan file Panduan Praktik Klinis")
        response = self.client.post(self.url_legalitas, {"aksi": "simpan_draft", **data})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.segar().aspek_legalitas.jenis_rumah_sakit_umum_atau_khusus, YA)
        self.upload()
        self.assertEqual(self.client.post(self.url_legalitas, {"aksi": "simpan_lanjut", **data}).status_code, 302)

    def test_jenis_dan_slug_terdaftar_lengkap(self):
        from apps.documents.models import JENIS_BUKTI, JENIS_SATU_CURRENT, SUBFOLDER_JENIS

        self.assertIn(JENIS, JENIS_BUKTI)
        self.assertIn(JENIS, JENIS_SATU_CURRENT)
        self.assertEqual(SLUG_BUKTI[JENIS], SLUG)
        self.assertEqual(SUBFOLDER_JENIS[JENIS], "legalitas/panduan_praktik_klinis")
        self.assertEqual(JENIS.label, "Panduan Praktik Klinis")


@skipUnless(TEMPLATE_ADA, "template PDF resmi belum tersedia")
class EksporTests(ExportTestBase):
    """PPK ikut mekanisme lampiran Export PDF; skor dan template resmi tidak berubah."""

    def upload_ppk(self, nama="ppk.pdf", isi="PPK UJI"):
        return dokumen_services.upload_dokumen(
            kredensial=self.segar(), jenis=JENIS, berkas=unggah_pdf(nama, isi), oleh=self.admin
        )

    def test_lampiran_memuat_ppk_pada_kelompok_legalitas(self):
        from types import SimpleNamespace

        npwp = dokumen_services.upload_dokumen(
            kredensial=self.segar(), jenis=JenisDokumen.NPWP, berkas=unggah_pdf("npwp.pdf", "NPWP"), oleh=self.admin
        )
        ppk = self.upload_ppk()
        sertifikat = dokumen_services.upload_dokumen(
            kredensial=self.segar(), jenis=JenisDokumen.SERTIFIKAT_ACLS, berkas=unggah_pdf("acls.pdf", "ACLS"),
            oleh=self.admin,
        )
        hasil = lampiran.gabungkan(self.segar(), SimpleNamespace(data=TEMPLATE.read_bytes()), versi=1)
        daftar = hasil.snapshot()["dokumen"]
        self.assertEqual([d["jenis"] for d in daftar], ["NPWP", "PANDUAN_PRAKTIK_KLINIS", "SERTIFIKAT_ACLS"])
        self.assertEqual([d["dokumen_id"] for d in daftar], [npwp.pk, ppk.pk, sertifikat.pk])
        self.assertEqual(daftar[1]["jenis_label"], "Panduan Praktik Klinis")

    def test_ganti_ppk_tidak_mengubah_skor_dan_formulir_resmi(self):
        self.isi_identitas()
        self.isi_legalitas(**{BUTIR: YA})
        self.isi_sdm()
        self.isi_sarpras()
        self.isi_lainnya()
        tanpa = self.export()
        self.upload_ppk()
        dengan = self.export()
        for kunci in ("nilai", "sdm", "sarpras", "aspek_lainnya", "identitas"):
            if kunci in tanpa.snapshot:
                self.assertEqual(tanpa.snapshot[kunci], dengan.snapshot[kunci], kunci)
        self.assertEqual(tanpa.snapshot["nilai"]["total"], dengan.snapshot["nilai"]["total"])
        self.assertEqual(tanpa.snapshot["legalitas"]["jawaban"], dengan.snapshot["legalitas"]["jawaban"])
        jenis = [d["jenis"] for d in dengan.snapshot["lampiran"]["dokumen"]]
        self.assertIn("PANDUAN_PRAKTIK_KLINIS", jenis)
        # halaman formulir resmi (template asli) tidak berubah.
        self.assertEqual(dengan.snapshot["lampiran"]["halaman_formulir"], tanpa.snapshot["lampiran"]["halaman_formulir"])

    def test_pengajuan_lama_tanpa_ppk_dapat_dibuka_dan_pdf_lama_diunduh_tetapi_generate_ditolak(self):
        from apps.export_pdf.services import ExportDitolak
        from apps.kredensial.models import AspekLegalitas

        self.lengkapi()
        lama = self.export()
        AspekLegalitas.objects.filter(kredensial=self.kredensial).update(**{BUTIR: YA})
        self.assertEqual(self.client.get(reverse("kredensial:detail", args=[self.kredensial.pk])).status_code, 200)
        response = self.client.get(reverse("export_pdf:unduh", args=[self.kredensial.pk, lama.versi]))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(b"".join(response.streaming_content).startswith(b"%PDF"))
        response.close()
        self.generate()
        self.assertEqual(self.jumlah_export(), 1)
        with self.assertRaises(ExportDitolak) as exc:
            self.export()
        self.assertIn("Panduan Praktik Klinis", " ".join(exc.exception.alasan))

    def test_ppk_tetap_dilampirkan_saat_jawaban_tidak(self):
        """Dokumen yang tersimpan tidak dihapus; mekanisme lampiran existing melampirkan semua dokumen current."""
        self.isi_identitas()
        self.isi_legalitas(**{BUTIR: YA})
        self.upload_ppk()
        self.isi_legalitas(**{BUTIR: TIDAK})
        self.isi_sdm()
        self.isi_sarpras()
        self.isi_lainnya()
        jenis = [d["jenis"] for d in self.export().snapshot["lampiran"]["dokumen"]]
        self.assertIn("PANDUAN_PRAKTIK_KLINIS", jenis)

    def test_inventaris_ekspor_monitoring_memuat_ppk(self):
        from apps.monitoring.ekspor_data import _inventaris_file

        ppk = self.upload_ppk()
        berkas = _inventaris_file([self.kredensial.pk])[str(self.kredensial.pk)]
        item = [b for b in berkas if b["id"] == ppk.pk and b["jenis"] == "dokumen"]
        self.assertEqual(len(item), 1)
        self.assertEqual((item[0]["tipe"], item[0]["current"], item[0]["galat"]), (JENIS, True, None))
