"""Export PDF resmi (Tahap 8): akses admin, prasyarat Review, nilai dari server, versi & snapshot append-only,
storage privat, unduh, kegagalan atomik, dan template immutable.

Semua data fiktif (alur Tahap 2-7 dengan ekstraktor palsu, storage temporary, HARI_INI tetap).
"""

import builtins
import copy
import io
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from unittest import mock, skipUnless

from django.db import IntegrityError
from django.test import override_settings
from django.urls import Resolver404, resolve, reverse

from apps.accounts.aktor import get_system_actor
from apps.documents.models import AppendOnlyError
from apps.export_pdf import mapping, overlay, services
from apps.export_pdf.models import SUBFOLDER_GENERATED, ExportPDF, StatusExport
from apps.kredensial import review
from apps.kredensial.models import AspekLegalitas, JawabanLegalitas, StatusKredensial
from apps.sarpras.tests.base import jawaban_min as sarpras_min
from apps.scoring import kredensial as aturan

from apps.sdm.tests.base import daftar_dokter_umum

from .base import (
    PERSENTASE_STANDAR,
    SHA256_TEMPLATE_RESMI,
    TEMPLATE,
    TEMPLATE_ADA,
    TOTAL_STANDAR,
    ExportTestBase,
    sha256_path,
    teks_area,
)


def pesan(response):
    return [str(m) for m in response.context["messages"]] if response.context else []


def pesan_redirect(client, response):
    return [str(m) for m in client.get(response.url).context["messages"]]


@skipUnless(TEMPLATE_ADA, "template PDF resmi belum tersedia")
class ExportBase(ExportTestBase):
    pass


# ---------------------------------------------------------------------------
# Akses
# ---------------------------------------------------------------------------


class AksesExportTests(ExportBase):
    def test_url(self):
        self.assertEqual(self.url_generate, f"/kredensial/{self.kredensial.pk}/dokumen-akhir/generate/")
        self.assertEqual(reverse("export_pdf:unduh", args=[self.kredensial.pk, 1]), f"/kredensial/{self.kredensial.pk}/dokumen-akhir/v1/unduh/")

    def test_generate_tanpa_login_bisa_dan_aktor_sistem(self):
        self.lengkapi()
        self.client.logout()
        response = self.generate()
        self.assertEqual(response.status_code, 302)
        self.assertNotIn("login", response.url)
        self.assertEqual(self.jumlah_export(), 1)
        export = ExportPDF.objects.get()
        self.assertEqual(export.dibuat_oleh, get_system_actor())
        self.assertEqual(export.dibuat_oleh_nama, "Sistem")

    def test_hanya_post(self):
        self.lengkapi()
        self.assertEqual(self.client.get(self.url_generate).status_code, 405)
        self.assertEqual(self.jumlah_export(), 0)

    def test_kredensial_tidak_ada_404(self):
        response = self.client.post(reverse("export_pdf:generate", args=[self.kredensial.pk + 999]))
        self.assertEqual(response.status_code, 404)

    def test_export_kredensial_lain_tidak_tercampur(self):
        self.lengkapi()
        lain = self.buat_kredensial(faskes=self.buat_faskes("K999", "RS Beta Fiktif"))
        # Kredensial lain belum lengkap: ditolak, dan export kredensial pertama tidak terpengaruh.
        self.generate(kredensial=lain)
        self.assertEqual(self.jumlah_export(lain), 0)
        self.generate()
        export = ExportPDF.objects.get()
        self.assertEqual(export.kredensial, self.kredensial)
        self.assertEqual(export.snapshot["kredensial"]["id"], self.kredensial.pk)


# ---------------------------------------------------------------------------
# Prasyarat: hanya Review FINAL
# ---------------------------------------------------------------------------


class KesiapanExportTests(ExportBase):
    def assertDitolak(self, *potongan):
        alasan = list(review.susun_review(self.segar()).hasil.alasan_belum_siap)
        self.assertTrue(alasan)
        response = self.generate()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("kredensial:review", args=[self.kredensial.pk]) + "#dokumen-akhir")
        self.assertEqual(self.jumlah_export(), 0)
        self.assertEqual(self.file_generated(), [])
        semua = " ".join(pesan_redirect(self.client, response))
        self.assertIn("Review belum siap dinilai", semua)
        for a in alasan:  # alasan sama persis dengan halaman Review
            self.assertIn(a, semua)
        for p in potongan:
            self.assertIn(p, semua)
        with self.assertRaises(services.ExportDitolak) as ctx:
            self.export()
        self.assertEqual(ctx.exception.alasan, alasan)

    def test_review_kosong_menolak_export(self):
        self.assertDitolak("Identitas PLKK belum lengkap", "Legalitas: 8 dari 8 butir belum dijawab.")

    def test_identitas_belum_lengkap_menolak(self):
        self.isi_legalitas()
        self.isi_sdm()
        self.isi_sarpras()
        self.isi_lainnya()
        self.assertDitolak("Identitas PLKK belum lengkap")

    def test_legalitas_invalid_menolak(self):
        self.lengkapi()
        AspekLegalitas.objects.filter(kredensial=self.kredensial).update(izin_operasional=JawabanLegalitas.YA)
        self.assertDitolak("Legalitas butir 1 (Surat Izin Operasional)")

    def test_sdm_dokter_umum_6_diterima_dan_bernilai_2(self):
        """Keputusan pemilik produk: 6 dokter umum atau lebih bernilai 2 (kotak ">6" pada formulir)."""
        self.lengkapi(teks_sdm=daftar_dokter_umum(6))
        export = self.export()
        self.assertEqual(export.snapshot["sdm"]["dokter_umum"], {"jumlah": 6, "nilai": 2, "pilihan": "LEBIH_6"})

    def test_sdm_dokter_umum_0_menolak(self):
        self.sdm_dokter_umum_tanpa_aturan(0)
        self.assertDitolak("SDM PERLU KONFIRMASI", "Jumlah dokter umum perlu dikonfirmasi")

    def test_sdm_belum_final_menolak(self):
        self.lengkapi()
        from apps.sdm import services as sdm_services

        sdm_services.kembali_ke_tahap_1(self.segar(), oleh=self.admin)
        self.assertDitolak("Daftar dokter aktif belum FINAL")

    def test_sarpras_belum_final_menolak(self):
        self.lengkapi()
        self.isi_sarpras(sarpras_min(genset="BELUM_DIJAWAB"), lengkap=False)
        self.assertDitolak("Sarana dan Prasarana: 1 dari 42 butir belum dijawab.")

    def test_aspek_lainnya_belum_final_menolak(self):
        self.isi_identitas()
        self.isi_legalitas()
        self.isi_sdm()
        self.isi_sarpras()
        self.assertDitolak("Aspek Lainnya: 4 dari 4 butir belum dijawab.")

    def test_nilai_tercatat_tidak_sinkron_menolak(self):
        self.lengkapi()
        self.isi_sarpras(lengkap=False)  # semua terjawab tetapi hanya Simpan Draft: nilai b tidak dicatat
        self.assertDitolak("Nilai Aspek Sarana dan Prasarana (b) belum dicatat")

    def test_review_siap_membuat_export(self):
        self.lengkapi()
        response = self.generate()
        self.assertEqual(response.status_code, 302)
        export = ExportPDF.objects.get()
        self.assertEqual((export.versi, export.kategori, export.persentase_tampil), (1, "A", PERSENTASE_STANDAR))
        semua = " ".join(pesan_redirect(self.client, response))
        self.assertIn("PDF resmi export v1 berhasil dibuat", semua)

    def test_status_kredensial_mengikuti_dokumen_akhir(self):
        # Matriks lengkap (gagal, ulang, revisi, dashboard) ada di test_status_kredensial.py.
        self.lengkapi()
        self.assertEqual(self.segar().status, StatusKredensial.IN_PROGRESS)
        self.export()
        self.assertEqual(self.segar().status, StatusKredensial.WAITING_SIGNED_DOCUMENT)
        self.upload_ttd()
        self.assertEqual(self.segar().status, StatusKredensial.COMPLETED)


# ---------------------------------------------------------------------------
# Nilai: selalu dari server (Tahap 7), tidak dari browser
# ---------------------------------------------------------------------------


class NilaiServerTests(ExportBase):
    def test_nilai_dari_client_diabaikan(self):
        self.lengkapi()
        lain = self.buat_kredensial(faskes=self.buat_faskes("K999", "RS Beta Fiktif"))
        palsu = {"a": 33, "b": 57, "c": 8, "total": 319, "percentage": "100", "persentase": "100", "kategori": "C",
                 "category": "C", "versi": 99, "kredensial": lain.pk, "snapshot": "{}", "is_final": "1"}  # fmt: skip
        self.generate(palsu)
        export = ExportPDF.objects.get()
        self.assertEqual(export.kredensial, self.kredensial)
        self.assertEqual(export.versi, 1)
        self.assertEqual((export.nilai_a, export.nilai_b, export.nilai_c), (17, 57, 8))
        self.assertEqual((export.total_nilai_akhir, export.kategori, export.persentase_tampil), (TOTAL_STANDAR, "A", PERSENTASE_STANDAR))

    def test_review_dihitung_ulang_saat_export(self):
        self.lengkapi(sarpras=sarpras_min())
        # Halaman Review sudah terbuka (nilai lama), lalu data berubah sebelum tombol ditekan.
        self.client.get(reverse("kredensial:review", args=[self.kredensial.pk]))
        self.isi_sarpras()  # b: 0 -> 57
        with mock.patch("apps.export_pdf.services.review.susun_review", wraps=review.susun_review) as susun:
            self.generate()
        susun.assert_called_once()
        self.assertEqual(susun.call_args.args[0].pk, self.kredensial.pk)
        self.assertEqual(ExportPDF.objects.get().nilai_b, 57)

    def test_nilai_sama_persis_dengan_tahap_7(self):
        for sarpras, kategori in ((None, "A"), (sarpras_min(), "C")):
            with self.subTest(kategori=kategori):
                kredensial = self.buat_kredensial(periode=2030 if sarpras else 2031)
                self.kredensial = kredensial
                self.lengkapi(sarpras=sarpras)
                hasil = review.susun_review(self.segar()).hasil
                export = self.export()
                self.assertEqual((export.nilai_a, export.nilai_b, export.nilai_c), (hasil.a, hasil.b, hasil.c))
                self.assertEqual(
                    (export.nilai_berbobot_a, export.nilai_berbobot_b, export.nilai_berbobot_c),
                    (hasil.weighted_a, hasil.weighted_b, hasil.weighted_c),
                )
                self.assertEqual(export.total_nilai_akhir, hasil.total)
                self.assertEqual(export.persentase_fraction, hasil.persentase_exact)  # eksak, bukan float
                self.assertEqual(export.persentase_tampil, f"{hasil.persentase_tampil}".replace(".", ",") + "%")
                self.assertEqual(export.kategori, hasil.kategori)
                self.assertEqual(export.kategori, kategori)
                self.assertEqual(export.kategori, aturan.kategori_kredensial(export.persentase_fraction))
                self.assertEqual(export.nilai_maksimum, 319)

    def test_persentase_standar_79_94(self):
        self.lengkapi()
        export = self.export()
        self.assertEqual(export.persentase_exact, "25500/319")
        self.assertEqual(Fraction(export.persentase_exact), Fraction(255 * 100, 319))
        self.assertEqual(export.snapshot["nilai"]["persentase_tampil"], "79,94%")

    def test_nilai_tertulis_di_pdf(self):
        self.lengkapi()
        export = self.export()
        data = self.path_file(export.file).read_bytes()

        def isi(kunci):
            item = mapping.MAPPING[kunci]
            return teks_area(data, item.halaman, item.kotak).strip()

        self.assertEqual(isi("identitas.nama"), "RS Alfa")
        self.assertEqual((isi("nilai.a"), isi("nilai.b"), isi("nilai.c")), ("17", "57", "8"))
        self.assertEqual((isi("akhir.nilai_akhir.a"), isi("akhir.nilai_akhir.b"), isi("akhir.nilai_akhir.c")), ("68", "171", "16"))
        self.assertEqual(isi("akhir.total_nilai_akhir"), "255")
        self.assertEqual(isi("akhir.nilai_kredensial"), "79,94%")
        # Jumlah dokter umum (3) ditulis di samping pilihan "1 - 5".
        tanda = mapping.MAPPING["sdm.jumlah_dokter_umum"].opsi["1_5"]
        self.assertIn("jumlah dokter umum: 3", teks_area(data, 1, (300, tanda.y - 4, 412, tanda.y + 4)))


# ---------------------------------------------------------------------------
# Versi & snapshot (append-only)
# ---------------------------------------------------------------------------


class VersiExportTests(ExportBase):
    def test_export_pertama_v1(self):
        self.lengkapi()
        export = self.export()
        self.assertEqual(export.versi, 1)
        self.assertEqual(export.nama_file, "Formulir_Kredensial_K001_2026_v1.pdf")
        self.assertEqual(export.dibuat_oleh, self.admin)  # service menerima aktor apa pun; view memakai aktor sistem
        self.assertEqual(export.dibuat_oleh_nama, "admin")
        self.assertIsNotNone(export.dibuat_pada)
        self.assertEqual(export.status, StatusExport.GENERATED)
        self.assertEqual(export.versi_mapping, mapping.VERSI_MAPPING)
        self.assertEqual(export.peringatan, [])

    def test_export_kedua_v2_dan_v1_tetap(self):
        self.lengkapi()
        v1 = self.export()
        isi_v1 = self.path_file(v1.file).read_bytes()
        baris_v1 = ExportPDF.objects.filter(pk=v1.pk).values().get()
        v2 = self.export()
        self.assertEqual(v2.versi, 2)
        self.assertNotEqual(v2.file.name, v1.file.name)
        self.assertEqual(self.path_file(v1.file).read_bytes(), isi_v1)
        self.assertEqual(ExportPDF.objects.filter(pk=v1.pk).values().get(), baris_v1)
        self.assertEqual(len(self.file_generated()), 2)
        self.assertEqual(list(ExportPDF.objects.filter(kredensial=self.kredensial).values_list("versi", flat=True)), [2, 1])

    def test_export_ulang_setelah_data_berubah_membuat_versi_baru(self):
        self.lengkapi()
        v1 = self.export()
        snapshot_v1 = copy.deepcopy(v1.snapshot)
        hash_v1 = v1.sha256
        self.isi_sarpras(sarpras_min())  # revisi: b 57 -> 0
        v2 = self.export()
        self.assertEqual(v2.versi, 2)
        self.assertEqual((v2.nilai_b, v2.total_nilai_akhir, v2.kategori), (0, 84, "C"))
        lama = ExportPDF.objects.get(pk=v1.pk)
        self.assertEqual(lama.snapshot, snapshot_v1)  # snapshot lama tidak berubah
        self.assertEqual((lama.nilai_b, lama.total_nilai_akhir, lama.kategori), (57, TOTAL_STANDAR, "A"))
        self.assertEqual(sha256_path(self.path_file(lama.file)), hash_v1)
        self.assertEqual(lama.snapshot["sarpras"]["butir"]["genset"], {"pilihan": "YA", "nilai": 2})
        self.assertEqual(v2.snapshot["sarpras"]["butir"]["genset"], {"pilihan": "TIDAK", "nilai": 0})
        # v1 tetap dapat diunduh.
        response = self.client.get(reverse("export_pdf:unduh", args=[self.kredensial.pk, 1]))
        self.assertEqual(b"".join(response.streaming_content), self.path_file(lama.file).read_bytes())

    def test_snapshot_immutable(self):
        self.lengkapi()
        export = self.export()
        export.kategori = "C"
        with self.assertRaises(AppendOnlyError):
            export.save()
        with self.assertRaises(AppendOnlyError):
            ExportPDF.objects.filter(pk=export.pk).update(kategori="C")
        with self.assertRaises(AppendOnlyError):
            ExportPDF.objects.filter(pk=export.pk).delete()
        with self.assertRaises(AppendOnlyError):
            export.delete()
        self.assertEqual(ExportPDF.objects.get(pk=export.pk).kategori, "A")

    def test_isi_snapshot(self):
        self.lengkapi()
        snap = self.export().snapshot
        self.assertEqual(snap["kredensial"]["kode_faskes"], "K001")
        self.assertEqual(snap["identitas_plkk"]["nama"], "RS Alfa")
        self.assertEqual(snap["identitas_plkk"]["jenis"], "RUMAH_SAKIT_UMUM")
        self.assertEqual(snap["tanggal_acuan"], "2026-10-07")
        self.assertEqual(set(snap["legalitas"]["jawaban"].values()), {"TIDAK"})
        self.assertEqual(snap["sdm"]["dokter_umum"], {"jumlah": 3, "nilai": 1, "pilihan": "1_5"})
        self.assertEqual(len(snap["sdm"]["spesialis"]), 17)
        self.assertEqual(snap["sdm"]["spesialis"]["PENYAKIT_DALAM"], {"jumlah": 2, "nilai": 1, "pilihan": "ADA"})
        self.assertEqual(snap["sdm"]["spesialis"]["BEDAH"], {"jumlah": 0, "nilai": 0, "pilihan": "TIDAK"})
        self.assertEqual(len(snap["sdm"]["manual"]), 14)
        self.assertEqual(len(snap["sarpras"]["butir"]), 42)
        self.assertEqual(len(snap["aspek_lainnya"]["butir"]), 4)
        self.assertEqual(snap["nilai"]["kategori"], "A")
        self.assertNotIn("teks_mentah", str(snap))  # tidak ada raw OCR

    def test_snapshot_identitas_tidak_ikut_master_faskes(self):
        self.lengkapi()
        self.faskes.nama_faskes = "RS Alfa Nama Baru"
        self.faskes.save()
        snap = self.export().snapshot
        self.assertEqual(snap["identitas_plkk"]["nama"], "RS Alfa")  # snapshot kredensial, bukan master


# ---------------------------------------------------------------------------
# Storage & file PDF
# ---------------------------------------------------------------------------


class FileExportTests(ExportBase):
    def setUp(self):
        super().setUp()
        self.lengkapi()
        self.export_ = self.export()
        self.data = self.path_file(self.export_.file).read_bytes()

    def test_file_di_storage_privat_nama_uuid(self):
        self.assertDiStoragePrivat(self.export_.file, SUBFOLDER_GENERATED)
        self.assertNotIn("K001", self.export_.file.name)
        with self.assertRaises(Resolver404):
            resolve("/media/" + self.export_.file.name)

    def test_pdf_valid_jumlah_dan_ukuran_halaman_sama_template(self):
        from pypdf import PdfReader

        hasil = PdfReader(io.BytesIO(self.data), strict=False)
        template = PdfReader(str(TEMPLATE), strict=False)
        # File = formulir resmi (halaman pertama, sama dengan template) + Daftar Lampiran + dokumen asli (lihat test_lampiran).
        self.assertEqual(self.export_.jumlah_halaman, len(template.pages))  # jumlah_halaman = halaman formulir resmi
        self.assertEqual(len(hasil.pages), self.export_.info_lampiran["jumlah_halaman_total"])
        self.assertGreater(len(hasil.pages), len(template.pages))
        for a, b in zip(hasil.pages, template.pages):
            self.assertEqual(a.mediabox, b.mediabox)

    def test_hash_disimpan(self):
        self.assertEqual(self.export_.sha256, sha256_path(self.path_file(self.export_.file)))
        self.assertEqual(self.export_.ukuran_byte, len(self.data))
        self.assertEqual(self.export_.template_sha256, SHA256_TEMPLATE_RESMI)

    def test_area_tanda_tangan_kosong_tanpa_placeholder(self):
        # Pengesahan tidak diisi: placeholder template dihapus agar dapat ditulis tangan; tidak ada teks baru.
        for area in mapping.AREA_TANDA_TANGAN:
            hasil = teks_area(self.data, area.halaman, area.kotak)
            for placeholder in ("(Nama Kab/Kota, tanggal)", "(Nama Tim Penilai)", "(Nama Kepala Kantor Cabang)", "Jabatan"):
                self.assertNotIn(placeholder, hasil)
            self.assertLessEqual(set(hasil.split()), set(teks_area(TEMPLATE.read_bytes(), area.halaman, area.kotak).split()))

    def test_footer_hanya_nomor_halaman(self):
        footer = teks_area(self.data, 1, mapping.FOOTER[0].kotak)
        self.assertEqual(" ".join(footer.split()), "Halaman 1 dari 4")
        self.assertNotIn("Kode Faskes", footer)

    def test_nama_file_aman(self):
        kredensial = SimpleNamespace(kode_faskes_snapshot="../../etc/passwd\\x", periode=2026)
        self.assertEqual(services.nama_file_export(kredensial, 3), "Formulir_Kredensial_etc-passwd-x_2026_v3.pdf")
        kredensial.kode_faskes_snapshot = "../"
        self.assertEqual(services.nama_file_export(kredensial, 1), "Formulir_Kredensial_faskes_2026_v1.pdf")


# ---------------------------------------------------------------------------
# Unduh
# ---------------------------------------------------------------------------


class UnduhExportTests(ExportBase):
    def setUp(self):
        super().setUp()
        self.lengkapi()
        self.export_ = self.export()
        self.url = reverse("export_pdf:unduh", args=[self.kredensial.pk, 1])

    def test_admin_dapat_unduh(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertEqual(response["Cache-Control"], "no-store, private")
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertIn("Formulir_Kredensial_K001_2026_v1.pdf", response["Content-Disposition"])
        self.assertNotIn(self.media_root, response["Content-Disposition"])
        self.assertEqual(b"".join(response.streaming_content), self.path_file(self.export_.file).read_bytes())

    def test_unduh_tanpa_login_bisa(self):
        self.client.logout()
        response = self.client.get(self.url)
        self.addCleanup(response.close)  # Windows: tutup file sebelum folder TEMP dibersihkan.
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertEqual(response["Cache-Control"], "no-store, private")

    def test_versi_atau_kredensial_lain_404(self):
        self.assertEqual(self.client.get(reverse("export_pdf:unduh", args=[self.kredensial.pk, 2])).status_code, 404)
        lain = self.buat_kredensial(faskes=self.buat_faskes("K999", "RS Beta Fiktif"))
        self.assertEqual(self.client.get(reverse("export_pdf:unduh", args=[lain.pk, 1])).status_code, 404)
        self.assertEqual(self.client.get(reverse("export_pdf:unduh", args=[self.kredensial.pk + 999, 1])).status_code, 404)

    def test_file_hilang_404(self):
        self.path_file(self.export_.file).unlink()
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_hanya_get(self):
        self.assertEqual(self.client.post(self.url).status_code, 405)


# ---------------------------------------------------------------------------
# Kegagalan: tidak ada versi setengah jadi
# ---------------------------------------------------------------------------


class KegagalanExportTests(ExportBase):
    def setUp(self):
        super().setUp()
        self.lengkapi()

    def assertTanpaEfek(self):
        self.assertEqual(self.jumlah_export(), 0)
        self.assertEqual(self.file_generated(), [])

    def test_generasi_pdf_gagal(self):
        with mock.patch("apps.export_pdf.services.overlay.buat_pdf", side_effect=overlay.GenerasiPDFGagal("uji")):
            response = self.generate()
        self.assertTanpaEfek()
        self.assertIn("PDF resmi gagal dibuat: uji", " ".join(pesan_redirect(self.client, response)))

    def test_error_tak_terduga_saat_generasi(self):
        with mock.patch("apps.export_pdf.services.overlay.buat_pdf", side_effect=RuntimeError("uji")):
            with self.assertRaises(RuntimeError):
                self.export()
        self.assertTanpaEfek()

    def test_penyimpanan_gagal(self):
        from apps.documents.storage import penyimpanan_dokumen

        with mock.patch.object(penyimpanan_dokumen(), "save", side_effect=OSError("disk penuh (uji)")):
            with self.assertRaisesMessage(services.ExportError, "gagal disimpan ke storage"):
                self.export()
        self.assertTanpaEfek()

    def test_penyimpanan_gagal_setelah_chunk_pertama_file_parsial_dihapus(self):
        from django.core.files.base import ContentFile

        def potongan_gagal(berkas, *args, **kwargs):
            yield b"%PDF-file-parsial"
            raise OSError("disk penuh setelah chunk pertama (uji)")

        with mock.patch.object(ContentFile, "chunks", potongan_gagal):
            with self.assertRaisesMessage(services.ExportError, "gagal disimpan ke storage"):
                self.export()
        self.assertTanpaEfek()

    def test_database_gagal_setelah_file_tersimpan_file_dihapus(self):
        with mock.patch("apps.export_pdf.services.ExportPDF.objects.create", side_effect=IntegrityError("uji")):
            with self.assertRaises(services.ExportError):
                self.export()
        self.assertTanpaEfek()
        with mock.patch("apps.export_pdf.services.ExportPDF.objects.create", side_effect=RuntimeError("uji")):
            with self.assertRaises(RuntimeError):
                self.export()
        self.assertTanpaEfek()

    def test_snapshot_janggal_ditolak(self):
        from apps.export_pdf import snapshot

        with mock.patch("apps.export_pdf.services.snapshot.susun_snapshot", side_effect=snapshot.SnapshotTidakValid("uji")):
            with self.assertRaisesMessage(services.ExportError, "tidak dapat dijadikan dokumen akhir"):
                self.export()
        self.assertTanpaEfek()

    def test_template_berubah_ditolak(self):
        with override_settings(OFFICIAL_PDF_TEMPLATE_SHA256="0" * 64):
            with self.assertRaisesMessage(services.TemplateTidakValid, "SHA-256 tidak cocok"):
                self.export()
        self.assertTanpaEfek()

    def test_template_hilang_ditolak(self):
        with override_settings(OFFICIAL_PDF_TEMPLATE_PATH=Path(self.media_root) / "tidak-ada.pdf"):
            with self.assertRaisesMessage(services.TemplateTidakValid, "tidak ditemukan"):
                self.export()
        self.assertTanpaEfek()

    def test_versi_bentrok_tidak_meninggalkan_file(self):
        self.export()
        with mock.patch("apps.export_pdf.services._versi_terakhir", return_value=0):  # seolah admin lain baru membuat v1
            with self.assertRaisesMessage(services.ExportError, "bersamaan"):
                self.export()
        self.assertEqual(self.jumlah_export(), 1)
        self.assertEqual(len(self.file_generated()), 1)


# ---------------------------------------------------------------------------
# Template resmi immutable
# ---------------------------------------------------------------------------


class TemplateImmutableTests(ExportBase):
    def test_hash_template_sama_sebelum_dan_sesudah_export(self):
        self.lengkapi()
        sebelum = sha256_path(TEMPLATE)
        self.assertEqual(sebelum, SHA256_TEMPLATE_RESMI)
        mtime = TEMPLATE.stat().st_mtime_ns
        self.export()
        self.export()
        self.assertEqual(sha256_path(TEMPLATE), sebelum)
        self.assertEqual(TEMPLATE.stat().st_mtime_ns, mtime)

    def test_template_hanya_dibuka_mode_baca(self):
        self.lengkapi()
        asli = builtins.open
        panggilan = []

        def open_dicatat(file, mode="r", *args, **kwargs):
            panggilan.append((str(file), mode))
            return asli(file, mode, *args, **kwargs)

        with mock.patch("builtins.open", side_effect=open_dicatat):
            self.export()
        template = [mode for nama, mode in panggilan if Path(nama).resolve() == TEMPLATE.resolve()]
        self.assertEqual(template, ["rb"])
        self.assertTrue(all(not set(mode) & set("wax+") for nama, mode in panggilan if Path(nama).resolve() == TEMPLATE.resolve()))

    def test_export_menghasilkan_file_baru_bukan_template(self):
        self.lengkapi()
        export = self.export()
        self.assertNotEqual(self.path_file(export.file).resolve(), TEMPLATE.resolve())
        self.assertNotEqual(export.sha256, SHA256_TEMPLATE_RESMI)


# ---------------------------------------------------------------------------
# Teks panjang -> peringatan PERLU REVIEW (layout tidak rusak)
# ---------------------------------------------------------------------------


class TeksPanjangTests(ExportBase):
    def test_alamat_sangat_panjang_dipotong_dengan_peringatan(self):
        self.lengkapi()
        from apps.kredensial.models import IdentitasPLKK

        IdentitasPLKK.objects.filter(kredensial=self.kredensial).update(alamat="Jalan Fiktif Sangat Panjang " * 40)
        export = self.export()
        self.assertEqual(len(export.peringatan), 1)
        self.assertIn("Alamat", export.peringatan[0])
        self.assertTrue(export.perlu_review)
        self.assertEqual(export.jumlah_halaman, 4)
        response = self.client.get(reverse("kredensial:review", args=[self.kredensial.pk]))
        self.assertContains(response, "PERLU REVIEW")


# ---------------------------------------------------------------------------
# UI: Review & ringkasan kredensial
# ---------------------------------------------------------------------------


class UIArsipTests(ExportBase):
    def test_review_belum_siap_tombol_nonaktif(self):
        response = self.client.get(reverse("kredensial:review", args=[self.kredensial.pk]))
        self.assertContains(response, "Dokumen Akhir / Arsip")
        self.assertContains(response, "data-generate-nonaktif")
        self.assertNotContains(response, f'action="{self.url_generate}"')

    def test_review_siap_tombol_generate(self):
        self.lengkapi()
        response = self.client.get(reverse("kredensial:review", args=[self.kredensial.pk]))
        self.assertContains(response, f'action="{self.url_generate}"')
        self.assertContains(response, "Generate PDF Resmi")
        self.assertNotContains(response, "data-generate-nonaktif")
        self.assertContains(response, "Belum ada PDF resmi")

    def test_setelah_generate_tabel_versi(self):
        self.lengkapi()
        response = self.client.get(self.generate().url)
        self.assertContains(response, 'data-export-versi="1"')
        self.assertContains(response, reverse("export_pdf:unduh", args=[self.kredensial.pk, 1]))
        self.assertContains(response, reverse("export_pdf:upload_ttd", args=[self.kredensial.pk, 1]))
        self.assertContains(response, "79,94%")
        self.assertContains(response, StatusExport.GENERATED.label)
        self.assertContains(response, ">Sistem</td>", html=False)

    def test_ringkasan_kredensial_menampilkan_arsip(self):
        self.lengkapi()
        self.export()
        response = self.client.get(reverse("kredensial:detail", args=[self.kredensial.pk]))
        self.assertContains(response, "Dokumen Akhir / Arsip")
        self.assertContains(response, 'data-export-versi="1"')
        self.assertContains(response, 'name="kembali" value="detail"')
        self.assertNotContains(response, f'action="{self.url_generate}"')  # generate hanya dari Review
