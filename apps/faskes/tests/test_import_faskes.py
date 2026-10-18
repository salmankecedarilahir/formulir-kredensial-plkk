"""Test command import_faskes dengan file Excel sintetis.

File Excel dibuat di folder temporary saat test berjalan. Nama kolom generik
("KODE", "NAMA", ...) hanya untuk test; test dataset asli ada di
test_dataset_asli.py.
"""

import hashlib
import tempfile
from io import StringIO
from pathlib import Path

from django.core.management import CommandError, call_command
from django.test import TestCase
from openpyxl import Workbook

from apps.faskes.models import Faskes, Wilayah

ROWS_DASAR = [
    ["Daftar faskes (judul di atas header)"],
    ["No", "KODE", "NAMA"],
    [1, "  K001 ", "  RS   Alfa  "],
    [2, "K002", "RS Beta"],
    [3, "K001", "RS Alfa"],  # duplikat persis
    [4, "K002", "rs beta"],  # duplikat, beda huruf besar/kecil
    [None, None, None],  # baris kosong
    [5, None, "RS Tanpa Kode"],  # tidak valid
    [6, 1234.0, "RS Kode Angka"],  # kode tersimpan sebagai angka
]


class ImportFaskesTestBase(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def buat_xlsx(self, sheets, nama="sampel.xlsx"):
        wb = Workbook()
        wb.remove(wb.active)
        for judul, rows in sheets.items():
            ws = wb.create_sheet(judul)
            for row in rows:
                ws.append(row)
        path = self.folder / nama
        wb.save(path)
        return path

    def jalankan(self, path, **opsi):
        out = StringIO()
        call_command("import_faskes", str(path), stdout=out, **opsi)
        return out.getvalue()

    def import_dasar(self, rows=ROWS_DASAR, **opsi):
        path = self.buat_xlsx({"Data": rows})
        return self.jalankan(path, kolom_kode="KODE", kolom_nama="NAMA", wilayah="DKI JAKARTA", **opsi)


class ImportFaskesCommandTests(ImportFaskesTestBase):
    def test_import_membersihkan_dan_menghapus_duplikat(self):
        output = self.import_dasar()

        self.assertEqual(list(Wilayah.objects.values_list("nama", flat=True)), ["DKI JAKARTA"])
        self.assertEqual(
            sorted(Faskes.objects.values_list("kode_faskes", "nama_faskes")),
            [("1234", "RS Kode Angka"), ("K001", "RS Alfa"), ("K002", "RS Beta")],
        )
        self.assertIn("Baris header               : 2", output)
        self.assertIn("Baris data (setelah header): 7", output)
        self.assertIn("  - kosong (dilewati)      : 1", output)
        self.assertIn("  - tidak valid (dilewati) : 1", output)
        self.assertIn("  - relevan/valid          : 5", output)
        self.assertIn("Sel dengan spasi dirapikan : 2", output)
        self.assertIn("Duplikat identik dibuang   : 2", output)
        self.assertIn("  - beda kapitalisasi saja : 1", output)
        self.assertIn("Faskes unik (per kode)     : 3", output)
        self.assertIn("Created                    : 3", output)
        self.assertIn("baris 8: kode kosong", output)
        self.assertIn("tersimpan sebagai angka", output)

    def test_import_ulang_tidak_menduplikasi(self):
        self.import_dasar()
        output = self.import_dasar()

        self.assertEqual(Faskes.objects.count(), 3)
        self.assertEqual(Wilayah.objects.count(), 1)
        self.assertIn("Created                    : 0", output)
        self.assertIn("Unchanged                  : 3", output)

    def test_nama_di_database_tidak_ditimpa_tanpa_izin(self):
        self.import_dasar()
        rows = [list(r) for r in ROWS_DASAR]
        rows[3] = [2, "K002", "RS Beta Baru"]
        rows[5] = [4, "K002", "RS Beta Baru"]

        with self.assertRaisesMessage(CommandError, "--perbarui-nama"):
            self.import_dasar(rows=rows)
        self.assertEqual(Faskes.objects.get(kode_faskes="K002").nama_faskes, "RS Beta")

        output = self.import_dasar(rows=rows, perbarui_nama=True)
        self.assertEqual(Faskes.objects.get(kode_faskes="K002").nama_faskes, "RS Beta Baru")
        self.assertIn("Updated                    : 1  (nama 1,", output)
        self.assertEqual(Faskes.objects.count(), 3)

    def test_dry_run_tidak_menyimpan(self):
        output = self.import_dasar(dry_run=True)

        self.assertIn("Created                    : 3", output)
        self.assertIn("DRY RUN", output)
        self.assertEqual(Faskes.objects.count(), 0)
        self.assertEqual(Wilayah.objects.count(), 0)

    def test_konflik_kode_di_wilayah_sama_membatalkan_import(self):
        rows = [["KODE", "NAMA"], ["K001", "RS Alfa"], ["K002", "RS Beta"], ["K001", "RS Gamma"]]
        with self.assertRaisesMessage(CommandError, "DKI JAKARTA / K001"):
            self.import_dasar(rows=rows)
        self.assertEqual(Faskes.objects.count(), 0)
        self.assertEqual(Wilayah.objects.count(), 0)

    def test_kode_sama_di_wilayah_berbeda_adalah_konflik_import_dibatalkan(self):
        """Kode PLKK adalah identitas utama (unik nasional): satu kode tidak boleh punya dua lokasi."""
        path = self.buat_xlsx(
            {
                "Data": [
                    ["KODE", "NAMA", "WILAYAH"],
                    ["K001", "RS Alfa", "DKI JAKARTA"],
                    ["K001", "RS Lain", "JAWA BARAT"],
                ]
            }
        )
        with self.assertRaisesMessage(CommandError, "K001"):
            self.jalankan(path, kolom_kode="KODE", kolom_nama="NAMA", kolom_wilayah="WILAYAH")
        self.assertEqual(Faskes.objects.count(), 0)

    def test_satu_nama_beberapa_kode_dilaporkan_dan_tetap_diimport(self):
        rows = [["KODE", "NAMA"], ["3204", "RS Tebet"], ["7113", "RS Tebet"]]
        output = self.import_dasar(rows=rows)
        self.assertIn("Nama dengan >1 kode (info) : 1", output)
        self.assertIn("DKI JAKARTA / RS Tebet: 3204, 7113", output)
        self.assertEqual(Faskes.objects.filter(nama_faskes="RS Tebet").count(), 2)

    def test_penanda_null_dianggap_kosong(self):
        rows = [["KODE", "NAMA"], ["K001", "RS Alfa"], ["NULL", "RS Null"], ["K003", "null"]]
        output = self.import_dasar(rows=rows)
        self.assertIn("baris 3: kode kosong", output)
        self.assertIn("baris 4: nama kosong", output)
        self.assertEqual(list(Faskes.objects.values_list("kode_faskes", flat=True)), ["K001"])

    def test_wilayah_dari_kolom(self):
        path = self.buat_xlsx(
            {
                "Data": [
                    ["Kode  Faskes", "Nama Faskes", "Provinsi"],
                    ["K001", "RS Alfa", "DKI JAKARTA"],
                    ["K002", "RS Beta", "dki jakarta"],
                    ["K003", "RS Gamma", "JAWA BARAT"],
                ]
            }
        )
        # Pencocokan header tidak peka huruf besar/kecil dan spasi berlebih.
        self.jalankan(path, kolom_kode="kode faskes", kolom_nama="NAMA FASKES", kolom_wilayah="provinsi")

        self.assertEqual(sorted(Wilayah.objects.values_list("nama", flat=True)), ["DKI JAKARTA", "JAWA BARAT"])
        self.assertEqual(Faskes.objects.filter(wilayah__nama="DKI JAKARTA").count(), 2)

    def test_mapping_default_sesuai_dataset_dki(self):
        path = self.buat_xlsx(
            {
                "Sheet": [
                    ["kode_wilayah", "nama_wilayah", "nama_tk", "kode_faskes_detil", "nama_faskes_detil"],
                    ["903", "DKI JAKARTA", "Pribadi A", "7780", "RS ANTAM MEDIKA"],
                    ["903", "DKI JAKARTA", "Pribadi B", "PPK-131121", "RSUP NASIONAL DR. CIPTO MANGUNKUSUMO "],
                ]
            }
        )
        self.jalankan(path)
        self.assertEqual(
            sorted(Faskes.objects.values_list("wilayah__nama", "kode_faskes", "nama_faskes")),
            [
                ("DKI JAKARTA", "7780", "RS ANTAM MEDIKA"),
                ("DKI JAKARTA", "PPK-131121", "RSUP NASIONAL DR. CIPTO MANGUNKUSUMO"),
            ],
        )

    def test_file_sumber_tidak_diubah(self):
        path = self.buat_xlsx({"Data": ROWS_DASAR})
        sebelum = hashlib.sha256(path.read_bytes()).hexdigest()
        self.jalankan(path, kolom_kode="KODE", kolom_nama="NAMA", wilayah="DKI JAKARTA")
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), sebelum)

    def test_mapping_kolom_wajib_lengkap(self):
        path = self.buat_xlsx({"Data": ROWS_DASAR})
        with self.assertRaisesMessage(CommandError, "Mapping kolom belum lengkap"):
            self.jalankan(path, kolom_kode=None, kolom_nama="NAMA", wilayah="DKI JAKARTA")

    def test_kolom_wilayah_dan_wilayah_tetap_tidak_boleh_bersamaan(self):
        path = self.buat_xlsx({"Data": ROWS_DASAR})
        with self.assertRaisesMessage(CommandError, "salah satu"):
            self.jalankan(path, kolom_kode="KODE", kolom_nama="NAMA", kolom_wilayah="X", wilayah="DKI JAKARTA")

    def test_kolom_tidak_ditemukan(self):
        path = self.buat_xlsx({"Data": ROWS_DASAR})
        with self.assertRaisesMessage(CommandError, "Tidak ditemukan baris header"):
            self.jalankan(path, kolom_kode="KODE PPK", kolom_nama="NAMA", wilayah="DKI JAKARTA")

    def test_baris_header_eksplisit_yang_salah(self):
        path = self.buat_xlsx({"Data": ROWS_DASAR})
        with self.assertRaisesMessage(CommandError, "tidak ada di baris 1"):
            self.jalankan(path, kolom_kode="KODE", kolom_nama="NAMA", wilayah="DKI JAKARTA", baris_header=1)

    def test_beberapa_sheet_wajib_memilih_sheet(self):
        path = self.buat_xlsx({"Ringkasan": [["Info"]], "Data": ROWS_DASAR})
        with self.assertRaisesMessage(CommandError, "--sheet"):
            self.jalankan(path, kolom_kode="KODE", kolom_nama="NAMA", wilayah="DKI JAKARTA")

        self.jalankan(path, sheet="Data", kolom_kode="KODE", kolom_nama="NAMA", wilayah="DKI JAKARTA")
        self.assertEqual(Faskes.objects.count(), 3)

    def test_file_tidak_ditemukan_rusak_atau_bukan_xlsx(self):
        with self.assertRaisesMessage(CommandError, "File tidak ditemukan"):
            self.jalankan(self.folder / "tidak-ada.xlsx", inspeksi=True)
        csv = self.folder / "data.csv"
        csv.write_text("KODE,NAMA\n")
        with self.assertRaisesMessage(CommandError, "Hanya file .xlsx"):
            self.jalankan(csv, inspeksi=True)
        rusak = self.folder / "rusak.xlsx"
        rusak.write_bytes(b"bukan zip")
        with self.assertRaisesMessage(CommandError, "Bukan file .xlsx yang valid"):
            self.jalankan(rusak, inspeksi=True)


class InspeksiCommandTests(ImportFaskesTestBase):
    def test_inspeksi_menampilkan_statistik_tanpa_isi_baris(self):
        path = self.buat_xlsx({"Ringkasan": [["Info"]], "Data": ROWS_DASAR})

        output = self.jalankan(path, inspeksi=True, sheet="Data")

        self.assertIn("['Ringkasan', 'Data']", output)
        self.assertIn('Sheet "Data"', output)
        self.assertIn("Baris header : 2 (ditebak", output)
        self.assertIn("Baris data   : 7", output)
        self.assertIn("KODE", output)
        # Isi sel tidak ditampilkan tanpa --contoh (melindungi data pribadi).
        self.assertNotIn("RS Tanpa Kode", output)
        self.assertNotIn("Alfa", output)
        self.assertIn("tidak ada data yang disimpan", output)
        self.assertEqual(Faskes.objects.count(), 0)

    def test_inspeksi_statistik_kolom_dan_contoh_nilai(self):
        rows = [["KODE", "NAMA"], ["K001", "RS Alfa"], ["K001", "RS Alfa"], ["NULL", None], [1234, "RS Beta"]]
        path = self.buat_xlsx({"Data": rows})

        output = self.jalankan(path, inspeksi=True, contoh=["nama", "TIDAK_ADA"])

        baris_kode = next(line for line in output.splitlines() if " KODE " in line)
        # terisi 4, kosong 0, NULL 1, unik 3 (K001, NULL, 1234), tipe teks 3 + angka 1
        self.assertRegex(baris_kode, r"KODE\s+4\s+0\s+1\s+3\s+teks 3, angka 1")
        self.assertIn("NAMA: 'RS Alfa' (2), 'RS Beta' (1)", output)
        self.assertIn("kolom 'tidak_ada' tidak ditemukan", output)
