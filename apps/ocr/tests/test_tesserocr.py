"""Engine OCR untuk Vercel (tesserocr, library Tesseract di dalam proses) dan batas waktu total OCR.

Test unit memakai modul tesserocr palsu sehingga berjalan di mana saja (termasuk Windows tanpa wheel tesserocr).
Test integrasi (tag `ocr_engine`) memakai tesserocr asli + data bahasa di apps/ocr/tessdata dan otomatis dilewati bila
paket tidak terpasang; jalankan di Linux (lingkungan yang sama dengan Vercel) untuk membuktikan OCR end-to-end.
"""

import hashlib
import importlib.util
import io
import json
import re
import sys
import tempfile
import time
import types
from pathlib import Path
from unittest import mock, skipUnless

from django.conf import settings
from PIL import Image
from django.test import SimpleTestCase, override_settings, tag

from apps.documents.tests.fixtures import KATA_ABSENSI, absensi_gambar, absensi_scan_pdf, pdf_tanpa_teks
from apps.ocr import pipeline
from apps.ocr.engines import (
    KEPALA_TSV,
    PESAN_SETUP_TESSEROCR,
    EkstraksiGagal,
    EngineTidakTersedia,
    HasilOcrGambar,
    OcrDinonaktifkan,
    TesseractCli,
    TesseractLib,
)
from apps.ocr.pipeline import EkstraktorLokal, buat_engine_ocr

TESSDATA = Path(settings.BASE_DIR) / "apps" / "ocr" / "tessdata"
HASH_TESSDATA = {
    "ind.traineddata": "45adaade8715f553c108334f603f24e4bc902fc6763892b5a9245afe230c82b4",
    "eng.traineddata": "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2",
}
# Baris TSV TANPA kepala, seperti keluaran PyTessBaseAPI.GetTSVText().
TSV_TANPA_KEPALA = (
    "1\t1\t0\t0\t0\t0\t0\t0\t100\t100\t-1\t\n"
    "5\t1\t1\t1\t1\t1\t0\t0\t10\t10\t90\tDAFTAR\n"
    "5\t1\t1\t1\t1\t2\t0\t0\t10\t10\t70\tHADIR\n"
    "5\t1\t2\t1\t1\t1\t0\t0\t10\t10\t80\tAndi\n"
)


def gambar_putih():
    from PIL import Image

    return Image.new("RGB", (20, 10), "white")


def modul_tesserocr_palsu(*, recognize=True, tsv=TSV_TANPA_KEPALA, galat_init=None, jeda=0.0):
    """Pengganti paket tesserocr: mencatat argumen API dan mengembalikan TSV tanpa kepala."""
    catatan = {}

    class ApiPalsu:
        def __init__(self, path, lang, psm):
            if galat_init is not None:
                raise galat_init
            catatan.update(path=path, lang=lang, psm=psm)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            catatan["ditutup"] = True

        def SetImage(self, gambar):  # noqa: N802 - nama method API tesserocr
            catatan["gambar"] = gambar

        def Recognize(self, timeout=0):  # noqa: N802
            catatan["timeout_ms"] = timeout
            time.sleep(jeda)
            return recognize

        def GetTSVText(self, halaman):  # noqa: N802
            return tsv

    modul = types.SimpleNamespace(
        PyTessBaseAPI=ApiPalsu,
        tesseract_version=lambda: "tesseract 5.5.1\n leptonica-1.85.0\n",
    )
    return modul, catatan


class TesseractLibTests(SimpleTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tessdata = Path(tmp.name)
        for bahasa in ("ind", "eng"):
            (self.tessdata / f"{bahasa}.traineddata").write_bytes(b"data uji")

    def pakai(self, modul):
        patch = mock.patch.dict(sys.modules, {"tesserocr": modul})
        patch.start()
        self.addCleanup(patch.stop)

    def test_paket_tidak_terpasang_gagal_rapi(self):
        self.pakai(None)  # import tesserocr -> ImportError
        with self.assertRaisesMessage(EngineTidakTersedia, PESAN_SETUP_TESSEROCR):
            TesseractLib(tessdata=self.tessdata).periksa()
        with self.assertRaisesMessage(EngineTidakTersedia, PESAN_SETUP_TESSEROCR):
            TesseractLib(tessdata=self.tessdata).baca_gambar(gambar_putih())

    def test_folder_atau_data_bahasa_tidak_ada(self):
        self.pakai(modul_tesserocr_palsu()[0])
        with self.assertRaisesMessage(EngineTidakTersedia, "OCR_TESSDATA_DIR"):
            TesseractLib(tessdata=self.tessdata / "tidak-ada").periksa()
        (self.tessdata / "ind.traineddata").unlink()
        with self.assertRaisesMessage(EngineTidakTersedia, "ind") as ctx:
            TesseractLib(tessdata=self.tessdata).periksa()
        self.assertNotIn(str(self.tessdata), str(ctx.exception))  # path server tidak dibocorkan

    def test_label_versi_dan_bahasa(self):
        self.pakai(modul_tesserocr_palsu()[0])
        with mock.patch("apps.ocr.engines.versi_paket", return_value="2.11.0"):
            self.assertEqual(
                TesseractLib(tessdata=self.tessdata).periksa(), "tesseract 5.5.1 (ind+eng) via tesserocr 2.11.0"
            )

    def test_baca_gambar_memakai_tsv_yang_sama_dengan_cli(self):
        modul, catatan = modul_tesserocr_palsu()
        self.pakai(modul)
        gambar = gambar_putih()

        hasil = TesseractLib(tessdata=self.tessdata, bahasa="ind+eng", timeout_detik=7).baca_gambar(gambar)

        self.assertEqual(hasil, HasilOcrGambar("DAFTAR HADIR\n\nAndi", 80.0))
        self.assertEqual(catatan["lang"], "ind+eng")
        self.assertEqual(catatan["psm"], 3)
        self.assertTrue(catatan["path"].startswith(str(self.tessdata)))
        self.assertIs(catatan["gambar"], gambar)  # dari memori: tanpa file sementara
        self.assertEqual(catatan["timeout_ms"], 7000)
        self.assertTrue(catatan["ditutup"])
        self.assertTrue(KEPALA_TSV.startswith("level\t"))

    def test_timeout_diperketat_oleh_sisa_batas_waktu(self):
        modul, catatan = modul_tesserocr_palsu()
        self.pakai(modul)
        TesseractLib(tessdata=self.tessdata, timeout_detik=60).baca_gambar(gambar_putih(), timeout_detik=12.5)
        self.assertEqual(catatan["timeout_ms"], 12500)
        TesseractLib(tessdata=self.tessdata, timeout_detik=60).baca_gambar(gambar_putih(), timeout_detik=0.2)
        self.assertEqual(catatan["timeout_ms"], 1000)  # minimal 1 detik

    def test_recognize_gagal_dibedakan_timeout_atau_galat(self):
        self.pakai(modul_tesserocr_palsu(recognize=False, jeda=1.0)[0])
        with self.assertRaisesMessage(EkstraksiGagal, "batas waktu 1 detik"):
            TesseractLib(tessdata=self.tessdata, timeout_detik=1).baca_gambar(gambar_putih())
        self.pakai(modul_tesserocr_palsu(recognize=False)[0])
        with self.assertRaisesMessage(EkstraksiGagal, "gagal memproses gambar"):
            TesseractLib(tessdata=self.tessdata, timeout_detik=30).baca_gambar(gambar_putih())

    def test_gagal_inisialisasi_tanpa_membocorkan_path(self):
        self.pakai(modul_tesserocr_palsu(galat_init=RuntimeError("Failed to init API, path /var/task/rahasia"))[0])
        with self.assertRaises(EngineTidakTersedia) as ctx:
            TesseractLib(tessdata=self.tessdata).baca_gambar(gambar_putih())
        self.assertNotIn("/var/task", str(ctx.exception))


class PemilihanEngineTests(SimpleTestCase):
    @override_settings(OCR_ENGINE="tesseract-cli")  # default localhost; nilai default dicek test_deploy_settings
    def test_tesseract_cli_memakai_program_lokal(self):
        engine = buat_engine_ocr()
        self.assertIsInstance(engine, TesseractCli)
        self.assertEqual(engine.perintah, settings.OCR_TESSERACT_CMD)

    @override_settings(OCR_ENGINE="tesserocr")
    def test_tesserocr_memakai_tessdata_settings(self):
        engine = buat_engine_ocr()
        self.assertIsInstance(engine, TesseractLib)
        self.assertEqual(engine.tessdata, Path(settings.OCR_TESSDATA_DIR))
        self.assertEqual(engine.timeout_detik, settings.OCR_TIMEOUT_DETIK)

    @override_settings(OCR_ENGINE="tesserocr", OCR_DINONAKTIFKAN=True)
    def test_saklar_nonaktif_selalu_menang(self):
        self.assertIsInstance(buat_engine_ocr(), OcrDinonaktifkan)
        self.assertIsInstance(EkstraktorLokal().engine_ocr, OcrDinonaktifkan)


class EngineLambat:
    """Engine palsu: setiap halaman butuh `detik`; mencatat timeout yang diminta pipeline."""

    def __init__(self, detik, gagal_saat_timeout=False):
        self.detik = detik
        self.gagal_saat_timeout = gagal_saat_timeout
        self.timeout = []

    def periksa(self):
        return "lambat 1.0"

    def baca_gambar(self, gambar, *, timeout_detik=None):
        self.timeout.append(timeout_detik)
        if self.gagal_saat_timeout and timeout_detik is not None and timeout_detik < self.detik:
            time.sleep(max(timeout_detik, 0))
            raise EkstraksiGagal("OCR melebihi batas waktu.")
        time.sleep(self.detik)
        return HasilOcrGambar(f"halaman {len(self.timeout)}", 90.0)


class BatasWaktuTotalTests(SimpleTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def tulis(self, nama, isi):
        path = self.tmp / nama
        path.write_bytes(isi)
        return path

    def pdf_scan(self, halaman):
        from pypdf import PdfWriter

        writer = PdfWriter()
        for _ in range(halaman):
            writer.add_blank_page(width=200, height=200)
        buffer = io.BytesIO()
        writer.write(buffer)
        return self.tulis("scan.pdf", buffer.getvalue())

    def test_tanpa_batas_engine_dipanggil_tanpa_timeout_tambahan(self):
        engine = EngineLambat(0)
        hasil = EkstraktorLokal(engine_ocr=engine, dpi=20, batas_waktu_total=0).ekstrak(self.pdf_scan(2), "PDF")
        self.assertEqual(engine.timeout, [None, None])
        self.assertEqual((hasil.jumlah_halaman, hasil.catatan), (2, ""))

    def test_sisa_waktu_diteruskan_ke_engine(self):
        engine = EngineLambat(0)
        EkstraktorLokal(engine_ocr=engine, dpi=20, batas_waktu_total=30).ekstrak(self.pdf_scan(1), "PDF")
        self.assertTrue(25 < engine.timeout[0] <= 30)

    def test_batas_tercapai_setelah_sebagian_halaman_hasil_parsial_dengan_catatan(self):
        engine = EngineLambat(1.2)  # halaman 3 dimulai saat sisa waktu < 1 detik -> berhenti
        hasil = EkstraktorLokal(engine_ocr=engine, dpi=20, batas_waktu_total=3, minimal_karakter=1).ekstrak(
            self.pdf_scan(5), "PDF"
        )
        self.assertEqual(hasil.metode, pipeline.METODE_OCR_LOKAL)
        self.assertEqual(hasil.jumlah_halaman, 2)
        self.assertEqual(hasil.teks, "halaman 1\n\nhalaman 2")  # hanya halaman yang benar-benar terbaca
        self.assertIn("hanya 2 halaman pertama yang dibaca", hasil.catatan)
        self.assertIn("3 detik", hasil.catatan)

    def test_halaman_timeout_karena_batas_total_tetap_parsial(self):
        engine = EngineLambat(2.5, gagal_saat_timeout=True)
        hasil = EkstraktorLokal(engine_ocr=engine, dpi=20, batas_waktu_total=4).ekstrak(self.pdf_scan(3), "PDF")
        self.assertEqual(hasil.jumlah_halaman, 1)
        self.assertIn("Batas waktu OCR server", hasil.catatan)

    def test_batas_tercapai_sebelum_satu_halaman_selesai_gagal_jelas(self):
        engine = EngineLambat(5, gagal_saat_timeout=True)
        with self.assertRaisesMessage(EkstraksiGagal, "OCR melebihi batas waktu server (2 detik)"):
            EkstraktorLokal(engine_ocr=engine, dpi=20, batas_waktu_total=2).ekstrak(self.pdf_scan(2), "PDF")
        engine = EngineLambat(5, gagal_saat_timeout=True)
        path = self.tulis("foto.png", absensi_gambar("PNG", dpi=30))
        with self.assertRaisesMessage(EkstraksiGagal, "OCR melebihi batas waktu server (2 detik)"):
            EkstraktorLokal(engine_ocr=engine, batas_waktu_total=2).ekstrak(path, "PNG")

    def test_galat_lain_tidak_disamarkan_sebagai_batas_waktu(self):
        class EngineRusak(EngineLambat):
            def baca_gambar(self, gambar, *, timeout_detik=None):
                raise EkstraksiGagal("Tesseract gagal memproses gambar (kode keluar 1).")

        with self.assertRaisesMessage(EkstraksiGagal, "kode keluar 1"):
            EkstraktorLokal(engine_ocr=EngineRusak(0), dpi=20, batas_waktu_total=30).ekstrak(self.pdf_scan(2), "PDF")


class KonfigurasiDeployTests(SimpleTestCase):
    """Data bahasa, paket, dan bundel fungsi Vercel harus konsisten agar OCR tersedia di Production."""

    def test_tessdata_terdaftar(self):
        for nama, sha in HASH_TESSDATA.items():
            with self.subTest(nama=nama):
                self.assertEqual(hashlib.sha256((TESSDATA / nama).read_bytes()).hexdigest(), sha)
                self.assertIn(sha, (TESSDATA / "README.md").read_text(encoding="utf-8"))
        self.assertEqual(Path(settings.OCR_TESSDATA_DIR), TESSDATA)

    def test_vercel_json_membawa_tessdata(self):
        konfigurasi = json.loads((Path(settings.BASE_DIR) / "vercel.json").read_text(encoding="utf-8"))
        fungsi = konfigurasi["functions"]["config/wsgi.py"]
        self.assertIn("apps/ocr/tessdata/**", fungsi["includeFiles"])
        # Batas waktu OCR default Vercel harus menyisakan waktu untuk upload, storage, dan database.
        self.assertLessEqual(35 + 15, fungsi["maxDuration"])

    def test_requirements_memasang_tesserocr_di_linux_saja(self):
        teks = (Path(settings.BASE_DIR) / "requirements.txt").read_text(encoding="utf-8")
        self.assertRegex(teks, re.compile(r'^tesserocr==2\.11\.0 ; sys_platform == "linux"$', re.MULTILINE))


def tesserocr_tersedia():
    return importlib.util.find_spec("tesserocr") is not None


@tag("ocr_engine")
@skipUnless(tesserocr_tersedia(), "Paket tesserocr tidak terpasang (test integrasi Linux/Vercel dilewati)")
class TesserocrAsliTests(SimpleTestCase):
    """OCR sungguhan dengan wheel tesserocr + data bahasa yang ikut di-deploy (sama dengan Vercel)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.engine = TesseractLib(tessdata=TESSDATA, bahasa="ind+eng", timeout_detik=60)

    def tulis(self, nama, isi):
        path = self.tmp / nama
        path.write_bytes(isi)
        return path

    def assertKataTerbaca(self, teks, minimal=0.9):  # noqa: N802
        terbaca = [k for k in KATA_ABSENSI if k.lower() in teks.lower()]
        self.assertGreaterEqual(len(terbaca) / len(KATA_ABSENSI), minimal, f"terbaca {terbaca}")

    def test_periksa_memakai_data_bahasa_yang_dideploy(self):
        self.assertRegex(self.engine.periksa(), r"^tesseract 5\.\d+\.\d+ \(ind\+eng\) via tesserocr ")

    def test_pdf_scan_absensi_dua_halaman(self):
        path = self.tulis("absensi.pdf", absensi_scan_pdf(jumlah_halaman=2))
        hasil = EkstraktorLokal(engine_ocr=self.engine).ekstrak(path, "PDF")
        self.assertEqual((hasil.metode, hasil.jumlah_halaman), (pipeline.METODE_OCR_LOKAL, 2))
        self.assertIn("pypdfium2", hasil.engine)
        self.assertKataTerbaca(hasil.teks)
        self.assertIn("Halaman 2", hasil.teks)

    def test_jpg_png_dan_miring_berkualitas_rendah(self):
        kasus = {
            "png": (absensi_gambar("PNG"), "PNG"),
            "jpg": (absensi_gambar("JPEG"), "JPEG"),
            "miring": (absensi_gambar("JPEG", dpi=130, miring=2.5, kualitas=35), "JPEG"),
        }
        for nama, (isi, tipe) in kasus.items():
            with self.subTest(nama=nama):
                hasil = EkstraktorLokal(engine_ocr=self.engine).ekstrak(self.tulis(f"{nama}.bin", isi), tipe)
                self.assertKataTerbaca(hasil.teks, minimal=0.8 if nama == "miring" else 0.9)
                self.assertIsNotNone(hasil.confidence)

    def test_halaman_kosong_tidak_menghasilkan_teks_karangan(self):
        hasil = EkstraktorLokal(engine_ocr=self.engine, dpi=100).ekstrak(self.tulis("kosong.pdf", pdf_tanpa_teks()), "PDF")
        self.assertEqual(hasil.teks, "")

    def test_timeout_nyata_pada_halaman_resolusi_tinggi(self):
        """Recognize() sungguhan dihentikan oleh batas waktu dan dilaporkan sebagai batas waktu, bukan teks kosong.

        Batas efektif dibuat sangat kecil (50 ms) agar hasilnya tidak bergantung pada kecepatan mesin: dengan batas 1 detik
        runner CI yang cepat menyelesaikan halaman 400 dpi sebelum batas habis. Tesseract tetap dijalankan sungguhan
        (tanpa mock pada Recognize); yang diganti hanya angka batas waktu halaman.
        """
        from apps.documents.tests.fixtures import absensi_gambar

        img = Image.open(io.BytesIO(absensi_gambar("PNG", dpi=400))).convert("RGB")
        mulai = time.monotonic()
        with mock.patch("apps.ocr.engines.batas_halaman", return_value=0.05):
            with self.assertRaisesMessage(EkstraksiGagal, "batas waktu"):
                TesseractLib(tessdata=TESSDATA, timeout_detik=60).baca_gambar(img, timeout_detik=1)
        self.assertLess(time.monotonic() - mulai, 8)  # berhenti, tidak menunggu OCR selesai


class MuatTesserocrTests(SimpleTestCase):
    def test_impor_dari_thread_non_utama_gagal_jelas_bukan_500(self):
        from apps.ocr.engines import PESAN_TESSEROCR_THREAD, muat_tesserocr

        with mock.patch.dict(sys.modules, {"tesserocr": None}):  # paksa import ulang
            with mock.patch("builtins.__import__", side_effect=ValueError("signal only works in main thread")):
                with self.assertRaisesMessage(EngineTidakTersedia, PESAN_TESSEROCR_THREAD):
                    muat_tesserocr()

    def test_ready_tidak_memuat_bila_ocr_dimatikan_atau_engine_cli(self):
        from django.apps import apps

        config = apps.get_app_config("ocr")
        for pengaturan in ({"OCR_DINONAKTIFKAN": True, "OCR_ENGINE": "tesserocr"}, {"OCR_ENGINE": "tesseract-cli"}):
            with self.subTest(pengaturan=pengaturan), override_settings(**pengaturan):
                with mock.patch("apps.ocr.engines.muat_tesserocr") as muat:
                    config.ready()
                muat.assert_not_called()
        with override_settings(OCR_ENGINE="tesserocr", OCR_DINONAKTIFKAN=False):
            with mock.patch("apps.ocr.engines.muat_tesserocr") as muat:
                config.ready()
            muat.assert_called_once()

    def test_ready_gagal_muat_tidak_menggagalkan_start_dan_dicatat(self):
        from django.apps import apps

        config = apps.get_app_config("ocr")
        for galat in (EngineTidakTersedia("paket belum terpasang"), RuntimeError("galat lain"), OSError("libtesseract.so hilang")):
            with self.subTest(galat=type(galat).__name__), override_settings(OCR_ENGINE="tesserocr", OCR_DINONAKTIFKAN=False):
                with mock.patch("apps.ocr.engines.muat_tesserocr", side_effect=galat):
                    with self.assertLogs("apps.ocr.apps", level="ERROR") as log:
                        config.ready()  # tidak boleh melempar
                self.assertIn("OCR tidak dapat dimuat saat start", log.output[0])
                self.assertIn(type(galat).__name__, log.output[0])

    def test_ocr_tetap_dilaporkan_tidak_tersedia_setelah_gagal_muat(self):
        from apps.ocr.engines import PESAN_SETUP_TESSEROCR

        with mock.patch.dict(sys.modules, {"tesserocr": None}):  # import tesserocr -> ImportError
            with self.assertRaisesMessage(EngineTidakTersedia, PESAN_SETUP_TESSEROCR):
                TesseractLib(tessdata=TESSDATA).baca_gambar(gambar_putih())
