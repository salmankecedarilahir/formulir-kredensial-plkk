"""Perintah manajemen deployment: ensure_demo_admin dan seed_demo (idempotent, sintetis, tanpa Excel/Tesseract)."""

import builtins
import io
import os
import tempfile
from pathlib import Path
from unittest import mock, skipUnless

from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings

from apps.accounts.aktor import USERNAME_AKTOR_SISTEM, get_system_actor
from apps.documents.models import Dokumen
from apps.documents.tests.blob_palsu import pasang_blob_palsu
from apps.export_pdf import services as export_services
from apps.export_pdf.models import ExportPDF, PDFBertandaTangan
from apps.export_pdf.tests.base import TEMPLATE_ADA
from apps.faskes.models import Faskes, Wilayah
from apps.kredensial.models import Kredensial, StatusKredensial

User = get_user_model()
SANDI = "Sandi-Uji-Demo-9x!Qm"  # nilai uji bukan kredensial nyata
FOLDER_PERINTAH = Path(__file__).resolve().parents[1] / "management" / "commands"


def jalankan(nama, *args, **kwargs):
    keluar = io.StringIO()
    call_command(nama, *args, stdout=keluar, stderr=io.StringIO(), **kwargs)
    return keluar.getvalue()


class EnsureDemoAdminTests(TestCase):
    def env(self, **kv):
        dasar = {"DEMO_ADMIN_USERNAME": "admin-demo", "DEMO_ADMIN_PASSWORD": SANDI}
        dasar.update(kv)
        return mock.patch.dict(os.environ, dasar, clear=False)

    def test_membuat_admin_staff_dan_superuser(self):
        with self.env():
            keluar = jalankan("ensure_demo_admin")
        user = User.objects.get(username="admin-demo")
        self.assertTrue(user.is_staff and user.is_superuser and user.is_active)
        self.assertTrue(user.check_password(SANDI))
        self.assertIn("dibuat", keluar)

    def test_password_tidak_pernah_dicetak(self):
        with self.env():
            keluar = jalankan("ensure_demo_admin") + jalankan("ensure_demo_admin")
        self.assertNotIn(SANDI, keluar)

    def test_idempotent_dua_kali_satu_user(self):
        with self.env():
            jalankan("ensure_demo_admin")
            awal = User.objects.get(username="admin-demo").password
            keluar = jalankan("ensure_demo_admin")
        self.assertEqual(User.objects.filter(username="admin-demo").count(), 1)
        self.assertEqual(User.objects.get(username="admin-demo").password, awal)  # hash tidak berganti
        self.assertIn("sudah sesuai", keluar)

    def test_memperbarui_password_dan_hak_akses(self):
        User.objects.create_user("admin-demo", password="lama-sekali-Aa1!", is_staff=False, is_active=False)
        with self.env():
            keluar = jalankan("ensure_demo_admin")
        user = User.objects.get(username="admin-demo")
        self.assertTrue(user.check_password(SANDI))
        self.assertTrue(user.is_staff and user.is_superuser and user.is_active)
        self.assertIn("diperbarui", keluar)
        self.assertEqual(User.objects.count(), 1)

    def test_tanpa_password_gagal_jelas(self):
        with self.env():
            os.environ.pop("DEMO_ADMIN_PASSWORD")
            with self.assertRaises(CommandError) as ctx:
                jalankan("ensure_demo_admin")
        self.assertIn("DEMO_ADMIN_PASSWORD", str(ctx.exception))
        self.assertFalse(User.objects.exists())

    def test_tanpa_username_gagal_jelas(self):
        with self.env():
            os.environ.pop("DEMO_ADMIN_USERNAME")
            with self.assertRaises(CommandError) as ctx:
                jalankan("ensure_demo_admin")
        self.assertIn("DEMO_ADMIN_USERNAME", str(ctx.exception))
        self.assertFalse(User.objects.exists())

    def test_password_lemah_ditolak_tanpa_membuat_user_dan_tanpa_membocorkan(self):
        with self.env(DEMO_ADMIN_PASSWORD="12345678"):
            with self.assertRaises(CommandError) as ctx:
                jalankan("ensure_demo_admin")
        self.assertNotIn("12345678", str(ctx.exception))
        self.assertFalse(User.objects.exists())

    def test_tidak_ada_nilai_bawaan_di_kode(self):
        sumber = (FOLDER_PERINTAH / "ensure_demo_admin.py").read_text(encoding="utf-8")
        self.assertNotRegex(sumber, r"environ\.get\(\s*[\"']DEMO_ADMIN_PASSWORD[\"']\s*,\s*[\"'][^\"']")


@skipUnless(TEMPLATE_ADA, "template PDF resmi belum tersedia")
class SeedDemoTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="plkk-test-seed-")
        self.addCleanup(tmp.cleanup)
        self.media_root = tmp.name
        pengaturan = override_settings(MEDIA_ROOT=self.media_root)
        pengaturan.enable()
        self.addCleanup(pengaturan.disable)
        self.admin = get_system_actor()

    def seed(self):
        return jalankan("seed_demo", "--periode", "2026")

    def kredensial(self, kode):
        return Kredensial.objects.get(faskes__kode_faskes=kode, periode=2026)

    def test_tiga_kredensial_a_b_c(self):
        self.seed()
        a, b, c = self.kredensial("DEMO-001"), self.kredensial("DEMO-002"), self.kredensial("DEMO-003")
        self.assertIn(a.status, (StatusKredensial.DRAFT, StatusKredensial.IN_PROGRESS))
        self.assertEqual(ExportPDF.objects.filter(kredensial=a).count(), 0)
        self.assertEqual(ExportPDF.objects.filter(kredensial=b).count(), 0)
        self.assertEqual(c.status, StatusKredensial.COMPLETED)
        exports = list(ExportPDF.objects.filter(kredensial=c).order_by("versi"))
        self.assertEqual([e.versi for e in exports], [1, 2])
        self.assertEqual(PDFBertandaTangan.objects.filter(export__kredensial=c).count(), 2)

    def test_faskes_demo_punya_kantor_demo_dan_tidak_menggandakan_saat_diulang(self):
        from apps.core.management.commands.seed_demo import FASKES_DEMO
        from apps.faskes.models import Faskes, KantorCabang, Wilayah

        self.seed()
        self.seed()
        wilayah = Wilayah.objects.get(nama="DEMO (Data Fiktif)")
        self.assertEqual(KantorCabang.objects.filter(wilayah=wilayah).count(), 1)
        self.assertEqual(Faskes.objects.filter(wilayah=wilayah).count(), len(FASKES_DEMO))
        self.assertFalse(Faskes.objects.filter(wilayah=wilayah, kantor__isnull=True).exists())  # tampil di dropdown berjenjang
        self.assertEqual(Wilayah.objects.count(), 1)  # tidak mengganggu master 11 Kanwil

    def test_b_siap_export(self):
        self.seed()
        b = self.kredensial("DEMO-002")
        # READY_FOR_EXPORT tidak dipakai alur mana pun: "siap export" = Review lolos, dibuktikan export berhasil di bawah.
        self.assertEqual(b.status, StatusKredensial.IN_PROGRESS)
        export = export_services.buat_export(b, oleh=self.admin)  # prasyarat Review terpenuhi
        self.assertEqual(export.versi, 1)

    def test_a_belum_bisa_export(self):
        self.seed()
        with self.assertRaises(export_services.ExportDitolak):
            export_services.buat_export(self.kredensial("DEMO-001"), oleh=self.admin)

    def test_idempotent_dijalankan_dua_kali_tanpa_data_ganda(self):
        self.seed()

        def hitung():
            return (
                Wilayah.objects.count(), Faskes.objects.count(), Kredensial.objects.count(), Dokumen.objects.count(),
                ExportPDF.objects.count(), PDFBertandaTangan.objects.count(),
            )

        awal = hitung()
        keluar = self.seed()
        self.assertEqual(hitung(), awal)
        self.assertEqual(keluar.count("sudah ada"), 3)
        self.assertEqual(Kredensial.objects.count(), 3)

    def test_data_fiktif_dan_nama_jelas(self):
        self.seed()
        self.assertEqual(set(Wilayah.objects.values_list("nama", flat=True)), {"DEMO (Data Fiktif)"})
        for faskes in Faskes.objects.all():
            self.assertIn("(Fiktif)", faskes.nama_faskes)
            self.assertTrue(faskes.kode_faskes.startswith("DEMO-"))

    def test_pdf_ttd_adalah_simulasi_bukan_tanda_tangan(self):
        from pypdf import PdfReader

        from apps.documents.services import berkas_lokal

        self.seed()
        ttd = PDFBertandaTangan.objects.first()
        with berkas_lokal(ttd.file) as path:
            teks = PdfReader(path).pages[0].extract_text()
        self.assertIn("SIMULASI DEMO", teks)
        self.assertIn("BUKAN TANDA TANGAN ASLI", teks)

    def test_tidak_membaca_excel_dan_tidak_memakai_tesseract(self):
        dibuka = []
        asli = builtins.open

        def rekam(file, *a, **kw):
            dibuka.append(str(file))
            return asli(file, *a, **kw)

        with mock.patch.object(builtins, "open", side_effect=rekam), mock.patch(
            "subprocess.run", side_effect=AssertionError("seed tidak boleh menjalankan subprocess/Tesseract")
        ):
            self.seed()
        terlarang = [p for p in dibuka if p.lower().endswith((".xlsx", ".xls", ".xlsm", ".csv")) or "dki jakarta" in p.lower()]
        self.assertEqual(terlarang, [])

    def test_sumber_tidak_membaca_dataset(self):
        sumber = (FOLDER_PERINTAH / "seed_demo.py").read_text(encoding="utf-8")
        for terlarang in ("read_excel", "load_workbook", "openpyxl", "pandas", "read_csv"):
            self.assertNotIn(terlarang, sumber)

    def test_tanpa_akun_admin_memakai_aktor_sistem(self):
        User.objects.all().delete()
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("DEMO_ADMIN_USERNAME", None)
            self.seed()
        sistem = User.objects.get(username=USERNAME_AKTOR_SISTEM)
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(self.kredensial("DEMO-001").dibuat_oleh, sistem)
        self.assertEqual(ExportPDF.objects.filter(kredensial=self.kredensial("DEMO-003")).first().dibuat_oleh, sistem)

    def test_berjalan_di_atas_blob_palsu(self):
        store, _ = pasang_blob_palsu(self)
        self.seed()

        def isi(awalan):
            return [n for n in store.objek if n.startswith(awalan + "/")]

        self.assertEqual(len(isi("generated_pdf")), 2)  # hanya C (v1, v2)
        self.assertEqual(len(isi("signed_pdf")), 2)
        self.assertEqual(len(isi("daftar_dokter")), 2)  # B dan C
        self.assertFalse(any(Path(self.media_root).rglob("*.pdf")))  # tidak ada yang jatuh ke filesystem
        self.assertEqual(self.kredensial("DEMO-003").status, StatusKredensial.COMPLETED)
