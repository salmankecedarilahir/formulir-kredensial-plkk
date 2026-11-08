"""PDF export = formulir resmi + Daftar Lampiran + seluruh dokumen asli current (apps/export_pdf/lampiran.py).

Dokumen uji SINTETIS dibuat di memori (PDF teks, PDF kosong, JPG, PNG); storage = folder temporary. Race nyata
PostgreSQL (upload/hapus vs export) ada di apps/kredensial/tests/test_hapus_konkurensi.py.
"""

import hashlib
import io
from pathlib import Path
from types import SimpleNamespace
from unittest import mock, skipUnless

from django.core.files.base import ContentFile
from django.db import models
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.documents import services as dokumen_services
from apps.documents.models import Dokumen, JenisDokumen, TipeFile
from apps.documents.tests.fixtures import gambar, unggah, unggah_pdf
from apps.export_pdf import lampiran, services
from apps.export_pdf.models import SUBFOLDER_GENERATED, ExportPDF
from apps.sdm.tests.base import SDMTestMixin

from .base import TEMPLATE, TEMPLATE_ADA, ExportTestBase, pdf_kosong


def pdf(data):
    from pypdf import PdfReader

    return PdfReader(io.BytesIO(data), strict=False)


def teks(data, halaman):
    return pdf(data).pages[halaman - 1].extract_text() or ""


@skipUnless(TEMPLATE_ADA, "template PDF resmi belum tersedia")
class GabungkanTests(SDMTestMixin, TestCase):
    """Unit: lampiran.gabungkan dengan formulir = template resmi 4 halaman (tanpa alur Review penuh)."""

    def setUp(self):
        super().setUp()
        self.formulir = SimpleNamespace(data=TEMPLATE.read_bytes())

    def upload(self, jenis, nama, isi, tipe="application/pdf", kredensial=None):
        return dokumen_services.upload_dokumen(
            kredensial=kredensial or self.kredensial, jenis=jenis, berkas=unggah(nama, isi, tipe), oleh=self.admin
        )

    def gabung(self):
        return lampiran.gabungkan(self.kredensial, self.formulir, versi=1)

    def test_tanpa_lampiran_formulir_dan_daftar_saja(self):
        hasil = self.gabung()
        self.assertEqual((hasil.halaman_formulir, hasil.halaman_daftar, hasil.jumlah_halaman_total), (4, 1, 5))
        self.assertEqual(len(pdf(hasil.data).pages), 5)
        self.assertIn("Tidak ada dokumen lampiran", teks(hasil.data, 5))
        self.assertEqual(hasil.snapshot()["dokumen"], [])

    def test_satu_lampiran_pdf_halaman_asli_utuh(self):
        asli = pdf_kosong(3)
        dok = self.upload(JenisDokumen.IZIN_OPERASIONAL, "izin-3hlm.pdf", asli)
        hasil = self.gabung()
        self.assertEqual(hasil.jumlah_halaman_total, 4 + 1 + 3)
        gabung = pdf(hasil.data)
        for i, halaman in enumerate(pdf(asli).pages):
            self.assertEqual(gabung.pages[5 + i].mediabox, halaman.mediabox)
        item = hasil.snapshot()["dokumen"][0]
        self.assertEqual((item["dokumen_id"], item["jumlah_halaman"], item["halaman_awal"], item["halaman_akhir"]), (dok.pk, 3, 6, 8))
        self.assertEqual(item["sha256"], dok.sha256)

    def test_beberapa_lampiran_campuran_dan_urutan_deterministik(self):
        # Diupload dengan urutan acak; hasil wajib: Izin -> Rekap SIP/Daftar Dokter -> SIP (urut waktu upload, lalu ID).
        sip_1 = self.upload(JenisDokumen.SIP, "sip-satu.jpg", gambar("JPEG", (300, 150)), "image/jpeg")
        rekap = self.upload(JenisDokumen.REKAP_SIP_DOKTER, "rekap-sip.pdf", unggah_pdf("rekap.pdf", "REKAP SIP UJI").read())
        sip_2 = self.upload(JenisDokumen.SIP, "sip-dua.png", gambar("PNG", (120, 240)), "image/png")
        izin = self.upload(JenisDokumen.IZIN_OPERASIONAL, "izin.pdf", unggah_pdf("izin.pdf", "IZIN OPERASIONAL UJI").read())
        hasil = self.gabung()

        urutan = [d["dokumen_id"] for d in hasil.snapshot()["dokumen"]]
        self.assertEqual(urutan, [izin.pk, rekap.pk, sip_1.pk, sip_2.pk])
        self.assertEqual(hasil.jumlah_halaman_total, 4 + 1 + 4)
        self.assertIn("IZIN OPERASIONAL UJI", teks(hasil.data, 6))
        self.assertIn("REKAP SIP UJI", teks(hasil.data, 7))
        gabung = pdf(hasil.data)
        lanskap, potret = gabung.pages[7].mediabox, gabung.pages[8].mediabox
        self.assertGreater(float(lanskap.width), float(lanskap.height))  # JPG melebar -> halaman lanskap
        self.assertLess(float(potret.width), float(potret.height))  # PNG meninggi -> halaman potret
        # Daftar lampiran: nomor, jenis, nama file asli, jumlah halaman, halaman pada file gabungan
        daftar = teks(hasil.data, 5)
        for isi in ("DAFTAR LAMPIRAN", "RS Alfa - Periode", "Surat Izin Operasional", "izin.pdf", "Rekap SIP Dokter",
                    "rekap-sip.pdf", "sip-satu.jpg", "sip-dua.png", "Jumlah lampiran: 4"):
            self.assertIn(isi, daftar)
        self.assertNotIn("dilampirkan tanpa perubahan", daftar)

    def test_bukti_dan_tabel_rekap_ikut_lampiran_excel_tidak(self):
        from apps.sdm.models import DokterRekapSIP, SumberRekap

        bukti = self.upload(JenisDokumen.NPWP, "npwp.pdf", unggah_pdf("npwp.pdf", "NPWP UJI").read())
        sertifikat = self.upload(JenisDokumen.SERTIFIKAT_ACLS, "acls.pdf", unggah_pdf("acls.pdf", "ACLS UJI").read())
        izin = self.upload(JenisDokumen.IZIN_OPERASIONAL, "izin.pdf", unggah_pdf("izin.pdf", "IZIN UJI").read())
        DokterRekapSIP.objects.create(kredensial=self.kredensial, sumber=SumberRekap.MANUAL, nama="dr. Fiktif Satu",
                                      nomor_sip="446/0009/SIP/UJI", kategori="DOKTER_UMUM")
        hasil = self.gabung()
        jenis = [d["jenis"] for d in hasil.snapshot()["dokumen"]]
        self.assertEqual(jenis, ["IZIN_OPERASIONAL", "REKAP_SIP_TABEL", "NPWP", "SERTIFIKAT_ACLS"])
        self.assertEqual([d["dokumen_id"] for d in hasil.snapshot()["dokumen"]], [izin.pk, None, bukti.pk, sertifikat.pk])
        self.assertIn("dr. Fiktif Satu", teks(hasil.data, 7))

    def test_teks_panjang_dibungkus_tidak_dipotong(self):
        """Audit PDF 8 Nov 2026: nomor SIP dan nama jenis dokumen yang panjang dulu terpotong "..."."""
        from apps.sdm.models import DokterRekapSIP, SumberRekap

        self.upload(JenisDokumen.BPJS_KETENAGAKERJAAN, "bpjs.pdf", unggah_pdf("bpjs.pdf", "BPJS UJI").read())
        DokterRekapSIP.objects.create(
            kredensial=self.kredensial, sumber=SumberRekap.MANUAL, kategori="DOKTER_SPESIALIS", spesialisasi="LAINNYA",
            nama="dr. Nama Dokter Fiktif Yang Sangat Panjang Sekali Untuk Uji Bungkus, Sp.OG", spesialisasi_lainnya="Obstetri dan Ginekologi",
            nomor_sip="446/0101/SIP/DINKES-KOTA-CONTOH/2024/LANJUTAN")
        hasil = self.gabung()
        daftar, tabel = " ".join(teks(hasil.data, 5).split()), "".join(teks(hasil.data, 6).split())
        self.assertIn("Sertifikat Kepesertaan BPJS Ketenagakerjaan", daftar)
        self.assertNotIn("...", daftar + tabel)
        self.assertIn("446/0101/SIP/DINKES-KOTA-CONTOH/2024/LANJUTAN", tabel)  # dibungkus, utuh setelah spasi dibuang
        self.assertIn("UjiBungkus,Sp.OG", tabel)

    def test_tabel_panjang_berpindah_halaman_dengan_nomor_konsisten(self):
        from apps.sdm.models import DokterRekapSIP, SumberRekap

        DokterRekapSIP.objects.bulk_create(
            DokterRekapSIP(kredensial=self.kredensial, sumber=SumberRekap.MANUAL, kategori="DOKTER_UMUM",
                           nama=f"dr. Dokter Fiktif Nomor {i} Dengan Nama Panjang Untuk Uji Halaman",
                           nomor_sip=f"446/{i:04d}/SIP/DINKES/2024")
            for i in range(1, 121))
        for i in range(60):
            self.upload(JenisDokumen.SERTIFIKAT_ACLS if i == 0 else JenisDokumen.SIP, f"lampiran-{i}.pdf",
                        unggah_pdf(f"lampiran-{i}.pdf", f"LAMPIRAN {i}").read())
        hasil = self.gabung()  # penjaga di gabungkan(): jumlah halaman daftar & total harus sesuai perhitungan
        tabel = next(item for item in hasil.lampiran if item.dokumen.jenis == "REKAP_SIP_TABEL")
        self.assertGreater(hasil.halaman_daftar, 1)
        self.assertGreater(tabel.jumlah_halaman, 2)
        isi = " ".join(teks(hasil.data, n) for n in range(tabel.halaman_awal, tabel.halaman_akhir + 1))
        self.assertIn("Nomor 120 Dengan", isi)
        self.assertIn(f"Rekap SIP Dokter - halaman {tabel.jumlah_halaman} dari {tabel.jumlah_halaman}", isi)
        self.assertIn("Jumlah dokter: 120.", isi)

    def test_daftar_dokter_aktif_masuk_kelompok_dua(self):
        sip = self.upload(JenisDokumen.SIP, "sip.pdf", unggah_pdf().read())
        daftar = self.upload(JenisDokumen.DAFTAR_DOKTER_AKTIF, "daftar.pdf", unggah_pdf().read())
        self.assertEqual([d.pk for d in lampiran.dokumen_lampiran(self.kredensial)], [daftar.pk, sip.pk])

    def test_dokumen_yang_diganti_tidak_dilampirkan(self):
        lama = self.upload(JenisDokumen.IZIN_OPERASIONAL, "izin-lama.pdf", unggah_pdf().read())
        baru = self.upload(JenisDokumen.IZIN_OPERASIONAL, "izin-baru.pdf", unggah_pdf("b.pdf", "BARU").read())
        hasil = self.gabung()
        self.assertEqual([d["dokumen_id"] for d in hasil.snapshot()["dokumen"]], [baru.pk])
        self.assertEqual(hasil.tidak_dilampirkan, 1)  # tetap tercatat di snapshot, tidak dicetak di Daftar Lampiran
        self.assertNotIn("sudah diganti", teks(hasil.data, 5))
        self.assertNotIn("izin-lama.pdf", teks(hasil.data, 5))
        self.assertTrue(Dokumen.objects.filter(pk=lama.pk).exists())  # riwayat tetap ada

    def test_lampiran_kredensial_lain_tidak_ikut(self):
        lain = self.buat_kredensial(faskes=self.buat_faskes("K777", "RS Beta"))
        self.upload(JenisDokumen.IZIN_OPERASIONAL, "izin-lain.pdf", unggah_pdf().read(), kredensial=lain)
        milik = self.upload(JenisDokumen.SIP, "sip.pdf", unggah_pdf().read())
        hasil = self.gabung()
        self.assertEqual([d["dokumen_id"] for d in hasil.snapshot()["dokumen"]], [milik.pk])
        self.assertNotIn("izin-lain.pdf", teks(hasil.data, 5))

    def test_file_asli_tidak_berubah(self):
        dok = self.upload(JenisDokumen.SIP, "sip.png", gambar("PNG"), "image/png")
        path = Path(self.media_root) / dok.file.name
        sebelum = path.read_bytes()
        self.gabung()
        self.assertEqual(path.read_bytes(), sebelum)
        self.assertEqual(hashlib.sha256(sebelum).hexdigest(), dok.sha256)

    def test_orientasi_exif_dihormati(self):
        from PIL import Image

        buffer = io.BytesIO()
        exif = Image.Exif()
        exif[0x0112] = 6  # diputar 90 derajat: 300x150 tersimpan, tampil 150x300 (potret)
        Image.new("RGB", (300, 150), "white").save(buffer, "JPEG", exif=exif)
        self.upload(JenisDokumen.SIP, "foto-hp.jpg", buffer.getvalue(), "image/jpeg")
        halaman = pdf(self.gabung().data).pages[5].mediabox
        self.assertLess(float(halaman.width), float(halaman.height))

    # --- kegagalan: export dibatalkan, tidak ada yang dilewati diam-diam -----------------------------
    def dokumen_mentah(self, isi, tipe=TipeFile.PDF, nama="rusak.pdf"):
        """Baris Dokumen dengan file apa adanya (melewati validasi upload, mewakili file yang rusak di storage)."""
        storage = Dokumen._meta.get_field("file").storage
        nama_tersimpan = storage.save(f"legalitas/{nama}", ContentFile(isi))
        return Dokumen.objects.create(
            kredensial=self.kredensial, jenis=JenisDokumen.SIP, file=nama_tersimpan, nama_file_asli=nama,
            tipe_file=tipe, ukuran_byte=len(isi), sha256=hashlib.sha256(isi).hexdigest(), diupload_oleh=self.admin,
        )

    def test_pdf_rusak_menggagalkan(self):
        self.dokumen_mentah(b"%PDF-1.4\nbukan pdf yang utuh")
        with self.assertRaisesMessage(lampiran.LampiranGagal, "rusak.pdf"):
            self.gabung()

    def test_gambar_rusak_menggagalkan(self):
        self.dokumen_mentah(b"\x89PNG\r\n\x1a\nrusak", TipeFile.PNG, "rusak.png")
        with self.assertRaisesMessage(lampiran.LampiranGagal, "gambar yang rusak"):
            self.gabung()

    def test_pdf_terenkripsi_menggagalkan(self):
        from .base import pdf_kosong as kosong

        self.dokumen_mentah(kosong(1, password="rahasia-uji"), nama="terkunci.pdf")
        with self.assertRaisesMessage(lampiran.LampiranGagal, "terenkripsi"):
            self.gabung()

    def test_file_tidak_ditemukan_menggagalkan(self):
        dok = self.upload(JenisDokumen.SIP, "hilang.pdf", unggah_pdf().read())
        (Path(self.media_root) / dok.file.name).unlink()
        with self.assertRaisesMessage(lampiran.LampiranGagal, "tidak ditemukan"):
            self.gabung()

    def test_isi_file_berubah_menggagalkan(self):
        dok = self.upload(JenisDokumen.SIP, "diubah.pdf", unggah_pdf().read())
        (Path(self.media_root) / dok.file.name).write_bytes(unggah_pdf("x.pdf", "DIUBAH").read())
        with self.assertRaisesMessage(lampiran.LampiranGagal, "SHA-256 tidak cocok"):
            self.gabung()

    def test_storage_gagal_dibaca_menggagalkan(self):
        self.upload(JenisDokumen.SIP, "sip.pdf", unggah_pdf().read())
        storage = Dokumen._meta.get_field("file").storage
        with mock.patch.object(type(storage), "open", side_effect=OSError("Blob gagal")):
            with self.assertRaisesMessage(lampiran.LampiranGagal, "tidak dapat dibaca dari storage"):
                self.gabung()

    def test_format_tidak_didukung_menggagalkan(self):
        dok = self.upload(JenisDokumen.SIP, "sip.pdf", unggah_pdf().read())
        dok.tipe_file = "DOCX"
        with self.assertRaisesMessage(lampiran.LampiranGagal, "tidak didukung"):
            lampiran._muat(dok)

    def test_terlalu_besar_ditolak_sebelum_file_dibaca(self):
        self.upload(JenisDokumen.SIP, "besar.pdf", pdf_kosong(5))
        with override_settings(EXPORT_PDF_UKURAN_MAKS_MB=0.001):
            with mock.patch.object(lampiran, "_muat") as muat:
                with self.assertRaisesMessage(lampiran.LampiranGagal, "melebihi batas"):
                    self.gabung()
        muat.assert_not_called()


@skipUnless(TEMPLATE_ADA, "template PDF resmi belum tersedia")
class ExportDenganLampiranTests(ExportTestBase):
    """Alur export penuh (Review FINAL) dengan lampiran."""

    def setUp(self):
        super().setUp()
        self.lengkapi()

    def path(self, export):
        return Path(self.media_root) / export.file.name

    def assert_unduh_ok(self, versi):
        response = self.client.get(reverse("export_pdf:unduh", args=[self.kredensial.pk, versi]))
        self.assertEqual(response.status_code, 200)
        # Dikonsumsi sampai habis: test client menutup file sendiri (Windows mengunci file temp yang masih terbuka).
        # Jangan panggil response.close() manual: itu mengirim request_finished yang menutup koneksi DB (PostgreSQL).
        self.assertEqual(b"".join(response.streaming_content)[:5], b"%PDF-")

    def file_generated(self):
        folder = Path(self.media_root) / SUBFOLDER_GENERATED
        return sorted(p.name for p in folder.rglob("*") if p.is_file()) if folder.exists() else []

    def test_file_export_valid_dan_snapshot_konsisten(self):
        export = self.export()
        data = self.path(export).read_bytes()
        info = export.info_lampiran
        dokumen = list(Dokumen.objects.filter(kredensial=self.kredensial, is_current=True))
        self.assertTrue(dokumen)
        self.assertEqual(len(pdf(data).pages), info["jumlah_halaman_total"])
        self.assertEqual(export.jumlah_halaman, info["halaman_formulir"])
        self.assertEqual({d["dokumen_id"] for d in info["dokumen"]}, {d.pk for d in dokumen})
        self.assertEqual({d["sha256"] for d in info["dokumen"]}, {d.sha256 for d in dokumen})
        self.assertEqual(export.sha256, hashlib.sha256(data).hexdigest())
        self.assertEqual(export.ukuran_byte, len(data))

    def test_halaman_formulir_identik_dengan_pdf_resmi_tanpa_lampiran(self):
        """Nilai, layout, dan isi formulir tidak berubah: halaman 1..4 = keluaran overlay resmi apa adanya."""
        with mock.patch.object(lampiran, "gabungkan", wraps=lampiran.gabungkan) as gabung:
            export = self.export()
        formulir = gabung.call_args.args[1].data
        data = self.path(export).read_bytes()
        for halaman in range(1, export.jumlah_halaman + 1):
            self.assertEqual(teks(data, halaman), teks(formulir, halaman))
            self.assertEqual(pdf(data).pages[halaman - 1].mediabox, pdf(formulir).pages[halaman - 1].mediabox)
        self.assertEqual(export.persentase_tampil, "79,94%")

    def test_versi_lama_tidak_berubah_setelah_dokumen_diganti(self):
        v1 = self.export()
        bytes_v1 = self.path(v1).read_bytes()
        snapshot_v1 = v1.snapshot
        dokumen_services.upload_dokumen(
            kredensial=self.segar(), jenis=JenisDokumen.IZIN_OPERASIONAL, berkas=unggah_pdf("izin-baru.pdf", "IZIN BARU"), oleh=self.admin
        )
        self.isi_legalitas()  # data berubah -> status kembali Sedang diisi, export berikutnya diizinkan
        v2 = self.export()
        v1.refresh_from_db()
        self.assertEqual(self.path(v1).read_bytes(), bytes_v1)
        self.assertEqual(v1.snapshot, snapshot_v1)
        self.assert_unduh_ok(1)
        nama_v2 = [d["nama_file_asli"] for d in v2.info_lampiran["dokumen"]]
        self.assertIn("izin-baru.pdf", nama_v2)
        self.assertNotEqual(v1.sha256, v2.sha256)

    def test_lampiran_gagal_export_dibatalkan_tanpa_file_maupun_baris(self):
        dok = Dokumen.objects.filter(kredensial=self.kredensial, is_current=True).first()
        (Path(self.media_root) / dok.file.name).unlink()
        status_awal = self.segar().status
        with self.assertRaisesMessage(services.LampiranTidakDapatDiproses, "tidak ditemukan"):
            self.export()
        self.assertEqual(ExportPDF.objects.count(), 0)
        self.assertEqual(self.file_generated(), [])
        self.assertEqual(self.segar().status, status_awal)

    def test_view_lampiran_gagal_pesan_jelas_bukan_500(self):
        with override_settings(EXPORT_PDF_UKURAN_MAKS_MB=0.001):
            response = self.generate(follow=True)
        self.assertEqual(response.status_code, 200)
        pesan = [str(m) for m in response.context["messages"]]
        self.assertTrue(any("melebihi batas" in p for p in pesan), pesan)
        self.assertEqual(ExportPDF.objects.count(), 0)
        self.assertEqual(self.file_generated(), [])

    def test_arsip_menampilkan_jumlah_lampiran(self):
        export = self.export()
        response = self.client.get(reverse("kredensial:review", args=[self.kredensial.pk]))
        self.assertContains(response, f"formulir + {len(export.info_lampiran['dokumen'])} lampiran")

    def test_export_lama_tanpa_info_lampiran_tetap_tampil(self):
        export = self.export()
        snapshot = dict(export.snapshot)
        snapshot.pop("lampiran")
        # meniru baris export sebelum fitur lampiran (ExportPDF append-only: QuerySet dasar khusus data uji)
        models.QuerySet.update(ExportPDF.objects.filter(pk=export.pk), snapshot=snapshot)
        response = self.client.get(reverse("kredensial:review", args=[self.kredensial.pk]))
        self.assertContains(response, "formulir saja")
        self.assert_unduh_ok(1)
