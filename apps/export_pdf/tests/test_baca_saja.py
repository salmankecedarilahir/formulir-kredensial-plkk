"""Render baca-saja (ZIP per Kanwil) = generator dan template Export PDF ASLI, dibandingkan halaman demi halaman.

Perbandingan visual: setiap halaman dirender pypdfium2 menjadi piksel lalu dibandingkan persis dengan PDF export
individual untuk pengajuan yang sama (bukan sekadar "PDF berhasil dibuat"). Semua data sintetis.
"""

import io
from unittest.mock import patch

from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext

from apps.export_pdf import baca_saja, mapping, services, snapshot
from apps.documents import masa_berlaku
from apps.faskes.models import Faskes, KantorCabang, Wilayah
from apps.kredensial import review
from apps.kredensial.models import Kredensial
from apps.kredensial.services import buat_kredensial
from apps.plkb import katalog as plkb, pdf as plkb_pdf
from apps.plkb.models import KredensialPLKB
from apps.pratama import katalog as pratama, pdf as pratama_pdf
from apps.pratama.models import FormulirPratama
from apps.pratama.tests.test_pdf import IDENTITAS
from apps.pratama.tests.test_pratama import dokumen_lengkap

from .base import TEMPLATE, ExportTestBase, render_area, teks_halaman

SKALA = 1.5
TULIS = ("INSERT", "UPDATE", "DELETE", "CREATE", "DROP", "ALTER")


def raster(pdf):
    """[(ukuran halaman pt, piksel RGB)] per halaman."""
    import pypdfium2 as pdfium

    dokumen = pdfium.PdfDocument(pdf)
    try:
        return [(tuple(round(v, 2) for v in dokumen[i].get_size()),
                 dokumen[i].render(scale=SKALA).to_pil().convert("RGB").tobytes()) for i in range(len(dokumen))]
    finally:
        dokumen.close()


def jumlah_halaman(pdf):
    from pypdf import PdfReader

    return len(PdfReader(io.BytesIO(pdf)).pages)


def teks(pdf):
    from pypdf import PdfReader

    return "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)


class VisualMixin:
    def assertSamaVisual(self, hasil, individual):
        a, b = raster(hasil), raster(individual)
        self.assertEqual(len(a), len(b), "jumlah halaman berbeda dari export individual")
        for nomor, ((ukuran_a, piksel_a), (ukuran_b, piksel_b)) in enumerate(zip(a, b), start=1):
            self.assertEqual(ukuran_a, ukuran_b, f"ukuran halaman {nomor} berbeda")
            self.assertTrue(piksel_a == piksel_b, f"halaman {nomor} berbeda secara visual dari export individual")

    def assertTanpaTulis(self, fungsi):
        with CaptureQueriesContext(connection) as q:
            hasil = fungsi()
        tulis = [x["sql"] for x in q.captured_queries if x["sql"].lstrip().upper().startswith(TULIS)]
        self.assertEqual(tulis, [], "render baca-saja tidak boleh menulis ke database")
        return hasil

    def assertBukanDesainBaru(self, pdf):
        isi = teks(pdf)
        for terlarang in ("SALINAN", "BELUM DIVERIFIKASI", "Belum diisi", "Isian Tersimpan", "Pertanyaan / Bidang",
                          "None", "{", "Jawaban tambahan"):
            self.assertNotIn(terlarang, isi)


class BacaSajaRSTests(VisualMixin, ExportTestBase):
    def test_rs_final_sama_persis_dengan_export_individual_halaman_demi_halaman(self):
        self.lengkapi()
        k = self.segar()
        status_awal = k.status
        hasil = self.assertTanpaTulis(lambda: baca_saja.render(self.segar()))
        self.assertEqual((self.jumlah_export(), self.segar().status), (0, status_awal))  # tidak membuat export/status
        self.assertEqual(hasil.lampiran, baca_saja.LAMPIRAN_TERGABUNG)
        export = self.export()
        individual = self.path_file(export.file).read_bytes()
        self.assertGreater(jumlah_halaman(individual), mapping.JUMLAH_HALAMAN + 1)  # formulir + Daftar Lampiran + dokumen
        self.assertSamaVisual(hasil.data, individual)
        self.assertBukanDesainBaru(hasil.data)

    def test_isian_draft_mengikuti_aturan_snapshot_resmi(self):
        # Untuk data FINAL, isian sebagian = isian export resmi tanpa baris yang hanya ada bila FINAL.
        self.lengkapi()
        k = self.segar()
        tanggal = masa_berlaku.hari_ini()
        r = review.susun_review(k, tanggal_acuan=tanggal)
        self.assertTrue(r.hasil.is_final)
        resmi = snapshot.isian(snapshot.susun_snapshot(k, r, tanggal_acuan=tanggal))
        hanya_final = {"akhir.total_nilai_akhir", "akhir.nilai_kredensial", "akhir.kategori"}
        self.assertEqual(baca_saja.isian_sebagian(k, r), {kunci: v for kunci, v in resmi.items() if kunci not in hanya_final})

    def test_rs_draft_sebagian_memakai_template_resmi_dengan_isian_kosong(self):
        self.isi_identitas()
        self.isi_legalitas()
        with self.assertRaises(services.ExportDitolak):  # export individual menolak formulir yang belum FINAL
            services.buat_export(self.segar(), oleh=self.admin)
        hasil = self.assertTanpaTulis(lambda: baca_saja.render(self.segar()))
        self.assertEqual(self.jumlah_export(), 0)
        data = hasil.data
        template = TEMPLATE.read_bytes()
        self.assertEqual([u for u, _ in raster(data)[:4]], [u for u, _ in raster(template)])
        for halaman in (1, 2, 3):  # seluruh teks template ada di halaman yang sama
            for baris in teks_halaman(template, halaman).splitlines():
                self.assertIn(baris.strip(), teks_halaman(data, halaman))
        self.assertIn(self.kredensial.nama_faskes_snapshot, teks_halaman(data, 1))
        self.assertIn("DAFTAR LAMPIRAN", teks_halaman(data, 5))
        self.assertBukanDesainBaru(data)

        def kotak(item):
            return (item.x - 2, item.y - 6, item.x + item.lebar + 2, item.y + 6) if hasattr(item, "lebar") else item.kotak

        # Belum diisi: area isian identik piksel dengan template kosong.
        kosong = [mapping.MAPPING["nilai.a"],
                  mapping.MAPPING["akhir.total_nilai_akhir"], mapping.MAPPING["akhir.nilai_kredensial"],
                  *mapping.MAPPING["sdm.apoteker"].opsi.values(), *mapping.MAPPING["sarpras.genset"].opsi.values(),
                  *mapping.MAPPING["akhir.kategori"].opsi.values()]
        for item in kosong:
            self.assertEqual(render_area(data, item.halaman, kotak(item)), render_area(template, item.halaman, kotak(item)),
                             item)
        # Terisi: tanda pada pilihan Legalitas yang tersimpan (Tidak) dan nama faskes tercetak di kotaknya.
        for item in (mapping.MAPPING["legalitas.izin_operasional"].opsi["TIDAK"], mapping.MAPPING["identitas.nama"]):
            self.assertNotEqual(render_area(data, item.halaman, kotak(item)), render_area(template, item.halaman, kotak(item)))
        self.assertEqual(render_area(data, 1, kotak(mapping.MAPPING["legalitas.izin_operasional"].opsi["YA"])),
                         render_area(template, 1, kotak(mapping.MAPPING["legalitas.izin_operasional"].opsi["YA"])))

    def test_rs_draft_kosong_tetap_template_resmi(self):
        k = Kredensial.objects.get(pk=self.kredensial.pk)
        hasil = self.assertTanpaTulis(lambda: baca_saja.render(k))
        self.assertEqual(jumlah_halaman(hasil.data), mapping.JUMLAH_HALAMAN + 1)  # formulir + Daftar Lampiran
        self.assertIn("Formulir Kredensial PLKK Rumah Sakit", teks_halaman(hasil.data, 1))
        self.assertIn("Tidak ada dokumen lampiran.", teks_halaman(hasil.data, 5))
        self.assertBukanDesainBaru(hasil.data)
        alamat = mapping.MAPPING["identitas.alamat"]
        area = (alamat.x - 2, min(alamat.y_baris) - 6, alamat.x + alamat.lebar, max(alamat.y_baris) + 6)
        self.assertEqual(render_area(hasil.data, 1, area), render_area(TEMPLATE.read_bytes(), 1, area))

    def test_lampiran_melebihi_batas_tetap_formulir_resmi_tanpa_gabungan(self):
        self.lengkapi()
        with self.settings(EXPORT_PDF_UKURAN_MAKS_MB=0.01):
            hasil = baca_saja.render(self.segar())
        self.assertEqual((hasil.lampiran, hasil.catatan), (baca_saja.LAMPIRAN_TERPISAH, ["LAMPIRAN_TIDAK_DAPAT_DIGABUNG"]))
        self.assertEqual(jumlah_halaman(hasil.data), mapping.JUMLAH_HALAMAN)
        export = self.export()
        self.assertSamaVisual(hasil.data, _halaman_awal(self.path_file(export.file).read_bytes(), mapping.JUMLAH_HALAMAN))

    def test_gangguan_storage_dicoba_ulang_bukan_pdf_tanpa_lampiran(self):
        self.lengkapi()
        from apps.export_pdf import lampiran

        def gagal(*args, **kwargs):
            raise lampiran.StorageSementaraGagal("uji")

        bahan = baca_saja.formulir(self.segar())
        with patch.object(lampiran, "gabungkan", gagal), self.assertRaises(baca_saja.RenderGagal) as ctx:
            baca_saja.selesaikan(bahan)
        self.assertEqual(ctx.exception.kode, "STORAGE_GAGAL")


def _halaman_awal(pdf, n):
    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter()
    for page in PdfReader(io.BytesIO(pdf)).pages[:n]:
        writer.add_page(page)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


@override_settings(KLASIFIKASI_FASKES_AKTIF=True, FORMULIR_PRATAMA_AKTIF=True, AUTH_WAJIB=False)
class BacaSajaPratamaPLKBTests(VisualMixin, TestCase):
    def setUp(self):
        dokumen_lengkap(self)
        self.w = Wilayah.objects.create(nama="KANWIL SINTETIS BACA")
        self.office = KantorCabang.objects.create(wilayah=self.w, nama="KANTOR SINTETIS BACA")

    def records(self, *, index=0, separuh=False, selesai=True):
        f = Faskes.objects.create(wilayah=self.w, kantor=self.office, kode_faskes=f"SINT-BACA-{index}",
                                  nama_faskes=f"KLINIK SINTETIS BACA {index}", jenis_faskes="KLINIK")
        k = buat_kredensial(faskes=f, periode=2026)
        answers = {}
        for cat in (pratama, plkb):
            items = (*cat.LEGALITAS, *cat.ITEM_SKOR)
            answers[cat.__name__] = {i["kode"]: i["pilihan"][index % len(i["pilihan"])]["kode"]
                                     for n, i in enumerate(items) if not separuh or n % 2 == 0}
        FormulirPratama.objects.filter(kredensial=k).update(identitas=IDENTITAS, jawaban=answers[pratama.__name__],
                                                            selesai=selesai)
        k.refresh_from_db()
        p = KredensialPLKB.objects.create(wilayah=self.w, kantor=self.office, nama=f"PLKB SINTETIS BACA {index}",
                                         periode=2026, identitas=IDENTITAS, jawaban=answers[plkb.__name__], selesai=selesai)
        return k, p, answers

    def test_pratama_dan_plkb_lengkap_sama_persis_dengan_export_individual(self):
        for index in range(3):
            k, p, _ = self.records(index=index)
            with self.subTest(form="pratama", index=index):
                hasil = self.assertTanpaTulis(lambda: baca_saja.render(Kredensial.objects.get(pk=k.pk)))
                self.assertSamaVisual(hasil.data, pratama_pdf.bangun_export(k, versi=1).data)
                self.assertEqual(hasil.lampiran, baca_saja.LAMPIRAN_TIDAK_ADA)
                self.assertBukanDesainBaru(hasil.data)
            with self.subTest(form="plkb", index=index):
                hasil = self.assertTanpaTulis(lambda: baca_saja.render(KredensialPLKB.objects.get(pk=p.pk)))
                self.assertSamaVisual(hasil.data, plkb_pdf.bangun_pdf(p))
                self.assertBukanDesainBaru(hasil.data)

    def test_draft_belum_lengkap_tetap_template_asli_tanpa_nilai_karangan(self):
        k, p, answers = self.records(separuh=True, selesai=False)
        with self.assertRaises(pratama_pdf.PdfTidakBisaDibuat):
            pratama_pdf.bangun_pdf(k)
        with self.assertRaises(plkb_pdf.PdfBelumLengkap):
            plkb_pdf.bangun_pdf(p)
        sebelum = (FormulirPratama.objects.values().get(kredensial=k), KredensialPLKB.objects.values().get(pk=p.pk))
        for cat, obj, judul in ((pratama, Kredensial.objects.get(pk=k.pk), "Formulir Kredensialing PLKK Pratama"),
                                (plkb, KredensialPLKB.objects.get(pk=p.pk), "Formulir Penilaian Kredensial PLKB")):
            with self.subTest(form=cat.__name__):
                hasil = self.assertTanpaTulis(lambda: baca_saja.render(obj))
                isi = teks(hasil.data)
                self.assertTrue(isi.startswith(judul), isi[:80])
                self.assertBukanDesainBaru(hasil.data)
                for bagian in ("A. ASPEK LEGALITAS", "B. ASPEK SUMBER DAYA MANUSIA", "D. ASPEK LAINNYA", "Total Nilai Akhir"):
                    self.assertIn(bagian, isi)
                terjawab = len(answers[cat.__name__])
                identitas_pilihan = 2 if cat is pratama else 1  # Jenis + Status Kepemilikan / Status Kepemilikan
                self.assertEqual(isi.count("(•)"), terjawab + identitas_pilihan)
                self.assertIn("Kategori Kredensial:", isi)
                self.assertNotRegex(isi, r"Kategori Kredensial: [ABC]")
                self.assertNotRegex(isi, r"\d+,\d{2}%")  # persentase hanya dicetak bila isian lengkap
        self.assertEqual(sebelum, (FormulirPratama.objects.values().get(kredensial=k),
                                   KredensialPLKB.objects.values().get(pk=p.pk)))

    def test_jawaban_di_luar_template_dicatat_bukan_dicetak_mentah(self):
        k, p, _ = self.records(separuh=True, selesai=False)
        FormulirPratama.objects.filter(kredensial=k).update(jawaban={"jawaban_lama": {"panjang": "Isi Lama Sintetis"}})
        hasil = baca_saja.render(Kredensial.objects.get(pk=k.pk))
        self.assertEqual(hasil.catatan, ["JAWABAN_DI_LUAR_TEMPLATE:1"])
        self.assertNotIn("Isi Lama Sintetis", teks(hasil.data))
        self.assertBukanDesainBaru(hasil.data)

    def test_batas_pdf_sama_dengan_batas_inventaris(self):
        from apps.monitoring import ekspor_data

        self.assertEqual(baca_saja.MAX_PDF, ekspor_data.MAX_PDF)
        self.assertLessEqual(baca_saja.MAX_PDF, 4_500_000)  # satu respons Vercel Function

