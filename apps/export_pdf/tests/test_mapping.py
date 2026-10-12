"""Validasi mapping overlay (apps/export_pdf/mapping.py).

1. Semua kunci wajib ada (identitas, legalitas, SDM, Sarpras, Aspek Lainnya, nilai, kategori) dan kode pilihan
   sama persis dengan katalog Tahap 2-7.
2. Semua elemen di dalam halaman, tidak saling tumpang tindih, dan tidak masuk area tanda tangan.
3. Koordinat cocok dengan template resmi (dibaca ulang dengan pypdfium2): di kanan setiap tanda ada label
   pilihan yang benar, di kirinya ":"; sel nilai kosong pada template; area tanda tangan berisi blok
   tanda tangan. Bukan uji pixel-perfect; penerimaan visual tetap di localhost.
"""

from unittest import skipUnless

from django.test import SimpleTestCase

from apps.aspek_lainnya import katalog as katalog_lainnya
from apps.export_pdf import mapping
from apps.export_pdf.snapshot import PILIHAN_DOKTER_UMUM, PILIHAN_SPESIALIS
from apps.kredensial.models import ITEM_LEGALITAS, JenisRumahSakit, StatusKepemilikan
from apps.sarpras import katalog as katalog_sarpras
from apps.sdm import katalog as katalog_sdm
from apps.sdm import services as sdm_services

from .base import TEMPLATE, TEMPLATE_ADA

KUNCI_IDENTITAS = (
    "identitas.nama",
    "identitas.alamat",
    "identitas.kode_pos",
    "identitas.nomor_telepon",
    "identitas.email",
    "identitas.npwp",
    "identitas.jenis",
    "identitas.status_kepemilikan",
    "identitas.nama_dokter_penanggung_jawab",
    "identitas.nomor_telepon_dokter_penanggung_jawab",
    "pemilik.nama_pemilik_pimpinan",
    "pemilik.nomor_telepon",
    "pemilik.email",
)
KUNCI_NILAI = (
    "nilai.a",
    "nilai.b",
    "nilai.c",
    "akhir.total_nilai.a",
    "akhir.total_nilai.b",
    "akhir.total_nilai.c",
    "akhir.nilai_akhir.a",
    "akhir.nilai_akhir.b",
    "akhir.nilai_akhir.c",
    "akhir.total_nilai_akhir",
    "akhir.nilai_kredensial",
    "akhir.kategori",
)


def label_pilihan_template():
    """{kunci mapping: {kode pilihan: label pada template}} dari katalog Tahap 2-7."""
    hasil = {
        "identitas.jenis": dict(JenisRumahSakit.choices),
        "identitas.status_kepemilikan": dict(StatusKepemilikan.choices),
        "akhir.kategori": {"A": "A", "B": "B", "C": "C"},
        "sdm.jumlah_dokter_umum": {"1_5": "1 - 5", "LEBIH_6": "> 6"},
    }
    for nama in ITEM_LEGALITAS:
        hasil[f"legalitas.{nama}"] = {"YA": "Ya", "TIDAK": "Tidak"}
    for kode, _ in katalog_sdm.SPESIALISASI_RESMI:
        hasil[f"sdm.spesialis.{kode}"] = {"TIDAK": "Tidak", "ADA": "Ada"}
    for nama in katalog_sdm.ITEM_MANUAL:
        hasil[f"sdm.{nama}"] = {"TIDAK": "Tidak", "YA": sdm_services.label_ya(nama)}
    for butir in katalog_sarpras.SEMUA_BUTIR:
        hasil[f"sarpras.{butir.kode}"] = {p.kode: p.label for p in butir.pilihan}
    for butir in katalog_lainnya.SEMUA_BUTIR:
        hasil[f"lainnya.{butir.kode}"] = {p.kode: p.label for p in butir.pilihan}
    return hasil


def _tumpang_tindih(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


class KunciMappingTests(SimpleTestCase):
    def test_kunci_identitas_lengkap(self):
        for kunci in KUNCI_IDENTITAS:
            self.assertIn(kunci, mapping.MAPPING)
        self.assertIsInstance(mapping.MAPPING["identitas.alamat"], mapping.Multibaris)
        self.assertEqual(len(mapping.MAPPING["identitas.alamat"].y_baris), 2)  # dua baris "Alamat" pada formulir

    def test_kunci_legalitas_8_butir(self):
        kunci = [k for k in mapping.MAPPING if k.startswith("legalitas.")]
        self.assertEqual(kunci, [f"legalitas.{n}" for n in ITEM_LEGALITAS])

    def test_kunci_sdm_dokter_umum_17_spesialis_14_manual(self):
        self.assertIn("sdm.jumlah_dokter_umum", mapping.MAPPING)
        self.assertEqual(
            [k for k in mapping.MAPPING if k.startswith("sdm.spesialis.")],
            [f"sdm.spesialis.{kode}" for kode in katalog_sdm.KODE_SPESIALISASI_RESMI],
        )
        self.assertEqual(len(katalog_sdm.KODE_SPESIALISASI_RESMI), 17)
        for nama in katalog_sdm.ITEM_MANUAL:
            self.assertIn(f"sdm.{nama}", mapping.MAPPING)
        self.assertEqual(len(katalog_sdm.ITEM_MANUAL), 14)

    def test_kunci_sarpras_42_butir_dan_aspek_lainnya_4_butir(self):
        self.assertEqual([k for k in mapping.MAPPING if k.startswith("sarpras.")], [f"sarpras.{k}" for k in katalog_sarpras.ITEM])
        self.assertEqual(len(katalog_sarpras.ITEM), 42)
        self.assertEqual([k for k in mapping.MAPPING if k.startswith("lainnya.")], [f"lainnya.{k}" for k in katalog_lainnya.ITEM])
        self.assertEqual(len(katalog_lainnya.ITEM), 4)

    def test_kunci_nilai_dan_kategori(self):
        for kunci in KUNCI_NILAI:
            self.assertIn(kunci, mapping.MAPPING)
        self.assertEqual(set(mapping.MAPPING["akhir.kategori"].opsi), {"A", "B", "C"})

    def test_tidak_ada_kunci_lain(self):
        semua = set(KUNCI_IDENTITAS) | set(KUNCI_NILAI) | set(label_pilihan_template())
        self.assertEqual(set(mapping.MAPPING), semua)

    def test_kode_pilihan_sama_dengan_katalog(self):
        harapan = label_pilihan_template()
        harapan["sdm.jumlah_dokter_umum"] = dict.fromkeys(PILIHAN_DOKTER_UMUM.values())
        for kode in katalog_sdm.KODE_SPESIALISASI_RESMI:
            harapan[f"sdm.spesialis.{kode}"] = dict.fromkeys(PILIHAN_SPESIALIS.values())
        for kunci, opsi in harapan.items():
            with self.subTest(kunci=kunci):
                self.assertEqual(set(mapping.MAPPING[kunci].opsi), set(opsi))

    def test_butir_tabel_memiliki_sel_nilai(self):
        for kunci, item in mapping.MAPPING.items():
            if kunci.startswith(("sdm.", "sarpras.", "lainnya.")):
                with self.subTest(kunci=kunci):
                    self.assertIsNotNone(item.nilai)
                    self.assertEqual(item.nilai.jenis, mapping.ANGKA)

    def test_area_tanda_tangan_dicadangkan(self):
        self.assertTrue(mapping.AREA_TANDA_TANGAN)
        for area in mapping.AREA_TANDA_TANGAN:
            self.assertEqual(area.halaman, mapping.JUMLAH_HALAMAN)
            self.assertLess(area.x0, area.x1)
            self.assertLess(area.y0, area.y1)


class GeometriMappingTests(SimpleTestCase):
    def test_semua_elemen_di_dalam_halaman(self):
        for nama, el in mapping.semua_elemen():
            with self.subTest(nama=nama):
                self.assertIn(el.halaman, range(1, mapping.JUMLAH_HALAMAN + 1))
                x0, y0, x1, y1 = el.kotak
                self.assertGreaterEqual(x0, 36)
                self.assertLessEqual(x1, mapping.LEBAR_HALAMAN - 36)
                self.assertGreaterEqual(y0, 18)
                self.assertLessEqual(y1, mapping.TINGGI_HALAMAN - 36)

    def test_tidak_ada_elemen_di_area_tanda_tangan(self):
        for area in mapping.AREA_TANDA_TANGAN:
            for nama, el in mapping.semua_elemen():
                if el.halaman == area.halaman:
                    with self.subTest(nama=nama):
                        self.assertFalse(_tumpang_tindih(el.kotak, area.kotak), f"{nama} masuk area tanda tangan")

    def test_elemen_tidak_saling_tumpang_tindih(self):
        elemen = list(mapping.semua_elemen())
        for i, (nama_a, a) in enumerate(elemen):
            for nama_b, b in elemen[i + 1 :]:
                if a.halaman == b.halaman and _tumpang_tindih(a.kotak, b.kotak):
                    self.fail(f"{nama_a} tumpang tindih dengan {nama_b}")

    def test_keterangan_dokter_umum_tidak_menabrak_kolom_bobot(self):
        item = mapping.MAPPING["sdm.jumlah_dokter_umum"]
        self.assertLessEqual(item.keterangan_x + item.keterangan_lebar, 413.3)  # garis kolom Bobot


@skipUnless(TEMPLATE_ADA, "template PDF resmi belum tersedia")
class MappingCocokTemplateTests(SimpleTestCase):
    """Koordinat diverifikasi terhadap template resmi (hanya dibaca)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        import pypdfium2 as pdfium

        cls.dokumen = pdfium.PdfDocument(str(TEMPLATE))
        cls.textpage = [cls.dokumen[i].get_textpage() for i in range(len(cls.dokumen))]

    @classmethod
    def tearDownClass(cls):
        cls.dokumen.close()
        super().tearDownClass()

    def teks(self, halaman, x0, y0, x1, y1):
        return self.textpage[halaman - 1].get_text_bounded(left=x0, bottom=y0, right=x1, top=y1).strip()

    def test_template_4_halaman(self):
        self.assertEqual(len(self.dokumen), mapping.JUMLAH_HALAMAN)
        for page in self.dokumen:
            self.assertEqual((round(page.get_width()), round(page.get_height())), (595, 842))

    def test_label_pilihan_tepat_di_kanan_tanda(self):
        for kunci, label in label_pilihan_template().items():
            for kode, tanda in mapping.MAPPING[kunci].opsi.items():
                with self.subTest(kunci=kunci, kode=kode):
                    kanan = self.teks(tanda.halaman, tanda.x + 4, tanda.y - 2.5, tanda.x + 4 + 160, tanda.y + 2.5)
                    self.assertTrue(kanan.startswith(label[kode]), f"{kanan!r} bukan {label[kode]!r}")
                    # Tanda tidak menimpa teks template: area tanda sendiri kosong.
                    self.assertEqual(self.teks(tanda.halaman, *tanda.kotak), "")

    def test_tanda_di_antara_titik_dua_dan_label(self):
        for kunci, item in mapping.MAPPING.items():
            if isinstance(item, mapping.Pilihan) and not kunci.startswith(("legalitas.", "akhir.")):
                for kode, tanda in item.opsi.items():
                    with self.subTest(kunci=kunci, kode=kode):
                        self.assertEqual(self.teks(tanda.halaman, tanda.x - 16, tanda.y - 2.5, tanda.x - 3.5, tanda.y + 2.5), ":")

    def test_isian_identitas_satu_baris_dengan_titik_dua(self):
        for kunci in KUNCI_IDENTITAS:
            item = mapping.MAPPING[kunci]
            if isinstance(item, mapping.Pilihan):
                continue
            for y in getattr(item, "y_baris", None) or (item.y,):
                with self.subTest(kunci=kunci, y=y):
                    self.assertEqual(self.teks(item.halaman, 228, y - 2.5, 234, y + 2.5), ":")
                    self.assertEqual(self.teks(item.halaman, item.x, y - 3, item.x + item.lebar, y + 3), "")

    def test_sel_nilai_kosong_pada_template(self):
        for kunci, item in mapping.MAPPING.items():
            sel = item.nilai if isinstance(item, mapping.Pilihan) else (item if item.jenis == mapping.ANGKA else None)
            if sel is not None:
                with self.subTest(kunci=kunci):
                    self.assertEqual(self.teks(sel.halaman, sel.x + 1, sel.y - 3, sel.x + sel.lebar - 1, sel.y + 3), "")

    def test_baris_nilai_aspek_dan_tabel_akhir(self):
        for kunci, label in (("nilai.a", "Nilai Aspek (a)"), ("nilai.b", "Nilai Aspek (b)"), ("nilai.c", "Nilai Aspek (c)")):
            item = mapping.MAPPING[kunci]
            self.assertEqual(self.teks(item.halaman, 400, item.y - 2.5, 468, item.y + 2.5), label)
        for kode, bobot in (("a", "4"), ("b", "3"), ("c", "2")):
            item = mapping.MAPPING[f"akhir.nilai_akhir.{kode}"]
            self.assertEqual(self.teks(4, 150, item.y - 2.5, 180, item.y + 2.5), kode)
            self.assertEqual(self.teks(4, 414, item.y - 2.5, 467, item.y + 2.5), bobot)
        item = mapping.MAPPING["akhir.total_nilai_akhir"]
        self.assertEqual(self.teks(4, 230, item.y - 2.5, 310, item.y + 2.5), "Total Nilai Akhir")
        item = mapping.MAPPING["akhir.nilai_kredensial"]
        self.assertIn("Nilai Kredensial", self.teks(4, 170, item.y - 2.5, 465, item.y + 2.5))

    def test_area_tanda_tangan_berisi_blok_tanda_tangan_template(self):
        area = mapping.AREA_TANDA_TANGAN[0]
        teks = self.teks(area.halaman, *area.kotak)
        for potongan in ("(Nama Kab/Kota, tanggal)", "Tim Penilai", "Menyetujui,", "(Nama Tim Penilai)", "Jabatan",
                         "(Nama Kepala Kantor Cabang)", "Kepala"):  # fmt: skip
            self.assertIn(potongan, teks)

    def test_margin_footer_kosong_pada_template(self):
        for teks in mapping.FOOTER:
            self.assertEqual(self.teks(teks.halaman, *teks.kotak), "")
