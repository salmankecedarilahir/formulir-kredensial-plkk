import tempfile
import zipfile
from contextlib import closing
from pathlib import Path

from django.test import SimpleTestCase
from openpyxl import Workbook

from apps.faskes.xlsx_stream import XlsxError, daftar_sheet, huruf_kolom, indeks_kolom, iter_baris

_WORKBOOK = """<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
 xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
<sheets><sheet name="Sheet" sheetId="1" r:id="rId1"/></sheets></workbook>"""

_RELS = """<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"
 Target="/xl/worksheets/sheet1.xml"/></Relationships>"""

# Meniru format dataset asli: string inline (t="inlineStr"), tanpa sharedStrings.
_SHEET = """<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>
<row r="1"><c r="A1" t="inlineStr"><is><t>kode</t></is></c><c r="C1" t="inlineStr"><is><t>nama</t></is></c></row>
<row r="2"><c r="A2" t="inlineStr"><is><t>0101</t></is></c><c r="B2" t="b"><v>1</v></c>
 <c r="C2" t="inlineStr"><is><r><t>RS </t></r><r><t>Kaya Teks</t></r></is></c></row>
<row r="4"><c t="n"><v>7.5</v></c><c><v>42</v></c><c t="str"><v>hasil formula</v></c></row>
</sheetData></worksheet>"""


class XlsxStreamTests(SimpleTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def test_indeks_dan_huruf_kolom(self):
        for huruf, indeks in [("A", 0), ("Z", 25), ("AA", 26), ("AB", 27), ("CP", 93), ("XFD", 16383)]:
            self.assertEqual(indeks_kolom(f"{huruf}12"), indeks)
            self.assertEqual(huruf_kolom(indeks), huruf)

    def test_inline_string_rich_text_bool_angka_dan_ref_kosong(self):
        path = self.folder / "inline.xlsx"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("xl/workbook.xml", _WORKBOOK)
            z.writestr("xl/_rels/workbook.xml.rels", _RELS)
            z.writestr("xl/worksheets/sheet1.xml", _SHEET)

        self.assertEqual(daftar_sheet(path), ["Sheet"])
        self.assertEqual(
            list(iter_baris(path, "Sheet")),
            [
                (1, {0: "kode", 2: "nama"}),
                (2, {0: "0101", 1: True, 2: "RS Kaya Teks"}),  # "0101" tetap teks
                (4, {0: 7.5, 1: 42, 2: "hasil formula"}),  # posisi dari urutan sel
            ],
        )
        self.assertEqual(
            list(iter_baris(path, "Sheet", kolom={2})),
            [(1, {2: "nama"}), (2, {2: "RS Kaya Teks"}), (4, {2: "hasil formula"})],
        )

    def test_shared_strings_dari_openpyxl(self):
        wb = Workbook()
        wb.active.title = "Data"
        wb.active.append(["a", None, " spasi "])
        wb.active.append([1, 2.5, "a"])
        path = self.folder / "shared.xlsx"
        wb.save(path)

        self.assertEqual(list(iter_baris(path, "Data")), [(1, {0: "a", 2: " spasi "}), (2, {0: 1, 1: 2.5, 2: "a"})])

    def test_iterasi_dihentikan_menutup_file(self):
        wb = Workbook()
        for i in range(50):
            wb.active.append([i])
        path = self.folder / "besar.xlsx"
        wb.save(path)
        with closing(iter_baris(path, "Sheet")) as rows:
            next(rows)
        path.unlink()  # gagal di Windows bila file masih terbuka

    def test_sheet_tidak_ada(self):
        wb = Workbook()
        path = self.folder / "satu.xlsx"
        wb.save(path)
        with self.assertRaisesMessage(XlsxError, "Sheet 'Lain' tidak ada"):
            list(iter_baris(path, "Lain"))
