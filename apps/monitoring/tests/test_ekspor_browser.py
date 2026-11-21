"""Opt-in Playwright against isolated Django test DB and a loopback private Blob emulator."""

import csv
import hashlib
import io
import json
import os
import threading
import time
import unittest
import zipfile
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import PurePosixPath
from unittest.mock import patch
from urllib.parse import urlparse

from django.contrib.auth.models import Permission
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings
from django.urls import reverse

from apps.documents import streaming
from apps.documents.models import Dokumen
from apps.documents.storage import PenyimpananBlobPrivat
from apps.export_pdf.models import ExportPDF, PDFBertandaTangan
from apps.kredensial.models import IdentitasPLKK, StatusKredensial

from .base import SANDI_UJI, DataMonitoring, akun

BLOCK = bytes(range(256)) * 256
MIB = 1024 * 1024
TOKEN = "vercel_blob_rw_Synthetic_ZZZ-test-only"


def digest(size):
    h = hashlib.sha256()
    for i in range(0, size, len(BLOCK)):
        h.update(BLOCK[:size - i])
    return h.hexdigest()


@contextmanager
def ukur_rss():
    import psutil

    parent = psutil.Process()
    stop = threading.Event()
    sample = {"server": [], "browser": []}

    def loop():
        while not stop.is_set():
            sample["server"].append(parent.memory_info().rss)
            browser = 0
            for proc in parent.children(recursive=True):
                try:
                    if any(a in proc.name().lower() for a in ("chrome", "chromium", "headless", "playwright")):
                        browser += proc.memory_info().rss
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
            sample["browser"].append(browser)
            stop.wait(0.025)

    thread = threading.Thread(target=loop, daemon=True)
    thread.start()
    try:
        time.sleep(.12)
        yield sample
    finally:
        stop.set()
        thread.join()


@unittest.skipUnless(os.environ.get("PLKK_UJI_BROWSER") == "1", "opt-in: Playwright/Chromium and psutil required")
@override_settings(MONITORING_EKSPOR_AKTIF=True, PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class BrowserEksporTests(DataMonitoring, StaticLiveServerTestCase):
    def setUp(self):
        self.siapkan_data()
        self.user = akun()
        self.user.user_permissions.add(Permission.objects.get(codename="ekspor_nasional", content_type__app_label="monitoring"))
        self.blobs = {}
        self.hits = {}
        self.sequence = 0
        self.app_errors = []
        self.page = None
        outer = self

        class BlobUji(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                name = urlparse(self.path).path.lstrip("/")
                if self.headers.get("Authorization") != f"Bearer {TOKEN}" or self.headers.get("Accept-Encoding") != "identity":
                    self.send_error(403)
                    return
                size, fault = outer.blobs.get(name, (0, "hilang"))
                outer.hits[name] = outer.hits.get(name, 0) + 1
                if fault == "hilang":
                    self.send_error(404)
                    return
                if fault == "sementara" and outer.hits[name] == 1:
                    self.send_error(503)
                    return
                if fault == "lambat":
                    time.sleep(.65)
                try:
                    self.send_response(200)
                    self.send_header("Content-Length", str(size))
                    self.end_headers()
                    for i in range(0, size, len(BLOCK)):
                        self.wfile.write(BLOCK[:size - i])
                        if size >= MIB:
                            time.sleep(.0006)
                except (ConnectionError, OSError):
                    return  # cancellation closes the socket

        server = ThreadingHTTPServer(("127.0.0.1", 0), BlobUji)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        real_target = streaming._tujuan_blob

        def internal_target(name, token):
            official = urlparse(real_target(name, token))
            assert official.netloc == "synthetic.private.blob.vercel-storage.com" and official.query == "cache=0"
            return f"http://127.0.0.1:{server.server_port}{official.path}?{official.query}"

        self.enterContext(patch.dict(os.environ, {"BLOB_READ_WRITE_TOKEN": TOKEN}))
        self.enterContext(patch.object(streaming, "_tujuan_blob", side_effect=internal_target))
        for model in (Dokumen, ExportPDF, PDFBertandaTangan):
            self.enterContext(patch.object(model._meta.get_field("file"), "storage", PenyimpananBlobPrivat()))

    def open_browser(self, *, deadline_uji=False):
        from playwright.sync_api import sync_playwright

        pw = self.enterContext(sync_playwright())
        browser = pw.chromium.launch(headless=True, args=["--js-flags=--max-old-space-size=64"])
        self.addCleanup(browser.close)
        self.page = browser.new_page(accept_downloads=True)
        if deadline_uji:
            self.page.add_init_script("""const fetchAsli = window.fetch;
                window.fetch = (target, options) => new URL(target, location.href).searchParams.get('file') === '4'
                  ? fetchAsli(target, {...options, signal: AbortSignal.timeout(200)}) : fetchAsli(target, options);""")
        self.page.set_default_timeout(20000)
        self.page.on("pageerror", lambda error: self.app_errors.append(str(error)))
        self.page.goto(self.live_server_url + reverse("monitoring:masuk"))
        self.page.locator("#id_username").fill(self.user.username)
        self.page.locator("#id_password").fill(SANDI_UJI)
        self.page.get_by_role("button", name="Masuk").click()
        self.page.get_by_role("heading", name="Monitoring Nasional").wait_for()

    def record(self, size, fault, folder="legalitas/sip"):
        self.sequence += 1
        name = f"{folder}/{self.sequence:032x}.pdf"
        self.blobs[name] = (size, fault)
        return {"file": name, "ukuran_byte": size, "sha256": digest(size)}

    def dok(self, obj, size=256, fault=None):
        return Dokumen.objects.create(kredensial=obj, jenis="SIP", nama_file_asli="..\\../../CON.pdf", tipe_file="PDF",
                                      **self.record(size, fault))

    def begin(self, *, one=None, region=None, branch=None):
        if self.page is None:
            self.open_browser()
        if one:
            self.page.goto(self.live_server_url + reverse("monitoring:ekspor") + f"?sumber=KREDENSIAL&objek_id={one.pk}")
        else:
            self.page.goto(self.live_server_url + reverse("monitoring:dashboard"))
            self.page.get_by_role("link", name="Download Semua Pengajuan").click()
        if region:
            self.page.select_option("#id_wilayah", str(region.pk))
        if branch:
            self.page.select_option("#id_kantor", str(branch.pk))
        with self.page.expect_response(lambda r: "/ekspor/mulai/" in r.url) as event:
            self.page.get_by_role("button", name="Siapkan inventaris ekspor").click()
        response = event.value
        self.assertTrue(response.ok, response.text())
        data = response.json()
        self.page.locator("#ekspor-indeks").wait_for()
        return data

    def build(self, part):
        self.page.locator("#ekspor-bagian li").nth(part - 1).get_by_role("button").click()
        self.page.locator("#ekspor-simpan").wait_for()

    def save_zip(self):
        with self.page.expect_download() as event:
            self.page.locator("#ekspor-simpan").click()
        return event.value.suggested_filename, event.value.path()

    def test_a_zip_asli_json_html_rekap_dan_retry(self):
        self.rs_1.nama_faskes = "  =uji"
        self.rs_1.save(update_fields=["nama_faskes"])
        obj = self.rs(self.rs_1)
        IdentitasPLKK.objects.create(kredensial=obj, alamat='<script>uji</script> ,"riwayat_snapshot_pdf": \u4f60\u597d')
        berhasil = self.dok(obj, size=128, fault="sementara")
        self.dok(obj, size=256, fault="hilang")
        self.dok(obj, size=512)
        lambat = self.dok(obj, size=1024, fault="lambat")
        pdf = ExportPDF.objects.create(kredensial=obj, versi=1, nilai_a=1, nilai_b=1, nilai_c=1, nilai_berbobot_a=4,
                                       nilai_berbobot_b=3, nilai_berbobot_c=2, total_nilai_akhir=9, persentase_exact="1/2",
                                       persentase_tampil="50%", kategori="C", nama_file="formulir.pdf",
                                       snapshot={"versi_snapshot": 1, "tanggal_acuan": "2026-11-20",
                                                 "kredensial": {"id": obj.pk},
                                                 "nilai": {"total": 9007199254740993},
                                                 "identitas_plkk": {"alamat": "Alamat historis", "email": "",
                                                                    "storage_key": "generated_pdf/internal.pdf"}},
                                       jumlah_halaman=1, **self.record(1024, None, "generated_pdf"))
        PDFBertandaTangan.objects.create(export=pdf, revisi=1, nama_file_asli="ttd.pdf", jumlah_halaman=1,
                                        jumlah_halaman_sesuai=True, **self.record(1024, None, "signed_pdf"))
        lama_kosong = ExportPDF.objects.create(kredensial=obj, versi=2, nilai_a=1, nilai_b=1, nilai_c=1, nilai_berbobot_a=4,
                                               nilai_berbobot_b=3, nilai_berbobot_c=2, total_nilai_akhir=9, persentase_exact="1/2",
                                               persentase_tampil="50%", kategori="C", nama_file="versi-lain.pdf", snapshot={},
                                               jumlah_halaman=1, **self.record(1024, None, "generated_pdf"))
        self.open_browser(deadline_uji=True)
        inv = self.begin(one=obj)
        self.assertEqual((inv["jumlah"], inv["jumlah_file"]), (1, 7))
        self.build(1)
        filename, path = self.save_zip()
        self.assertIn("PARSIAL", filename)
        with zipfile.ZipFile(path) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(len({n.lower() for n in z.namelist()}), len(z.namelist()))
            self.assertTrue(all(".." not in PurePosixPath(n).parts and "\\" not in n and not n.startswith("/") for n in z.namelist()))
            manifest = json.loads(z.read("MANIFEST.json"))
            self.assertEqual((manifest["jumlah_file"], manifest["file_gagal"]), (7, 2))
            self.assertEqual(next(f["galat"] for f in manifest["dokumen"] if f["jenis"] == "dokumen" and f["id"] == lambat.pk), "TIMEOUT")
            for f in manifest["dokumen"]:
                if f["hasil"] == "OK":
                    self.assertEqual(z.read(f["path"]), BLOCK[:f["byte"]])
                    self.assertEqual(f["sha256"], digest(f["byte"]))
            self.assertEqual(self.hits[berhasil.file.name], 2)
            ringkasan = z.read(next(n for n in z.namelist() if n.endswith("Ringkasan.html")))
            self.assertIn(b"&lt;script&gt;uji&lt;/script&gt;", ringkasan)
            jawaban = json.loads(z.read(next(n for n in z.namelist() if n.endswith("Jawaban.json"))))
            self.assertEqual(jawaban["identitas_plkk"]["alamat"], '<script>uji</script> ,"riwayat_snapshot_pdf": \u4f60\u597d')
            self.assertEqual(jawaban["scoring"]["versi_pdf"][0]["total_nilai_akhir"], 9)
            entry = manifest["pengajuan"][0]["snapshot_pdf"]
            raw_history = z.read(entry["path"])
            self.assertEqual(hashlib.sha256(raw_history).hexdigest(), entry["sha256"])
            history, kosong = json.loads(raw_history)["versi"]
            self.assertEqual((kosong["pdf_id"], kosong["status"]), (lama_kosong.pk, "TIDAK_TERSEDIA"))
            self.assertEqual(history["pdf_id"], pdf.pk)
            self.assertEqual(history["snapshot"]["nilai"]["total"], 9007199254740993)
            self.assertEqual(entry["status"], "PARSIAL")
            self.assertIs(history["berbeda_dari_jawaban_sekarang"], True)
            self.assertEqual(history["snapshot"]["identitas_plkk"], {"alamat": "Alamat historis", "email": ""})
            self.assertNotIn("riwayat_snapshot_pdf", jawaban)
            self.assertTrue(any(f["jenis"] == "formulir" and f["id"] == history["pdf_id"] for f in manifest["dokumen"]))
            recap = list(csv.DictReader(io.StringIO(z.read("Rekap-Seluruh-Pengajuan.csv").decode("utf-8-sig"))))
            self.assertTrue(recap[0]["nama"].startswith("'"))
        self.assertFalse(self.app_errors)

    def test_json_besar_unicode_array_null_dan_marker_tetap_utuh(self):
        obj = self.plkb(self.w_a, self.k_a1, "PLKB JSON Sintetis")
        obj.identitas = {"angka": 9007199254740993, "teks": '\u4f60\u597d ,"riwayat_snapshot_pdf": ',
                         "array": [None, 9007199254740993, ["\u03bb", None]], "panjang": "x" * 470000}
        obj.save(update_fields=["identitas"])
        self.open_browser()
        self.begin()
        self.build(1)
        _, path = self.save_zip()
        with zipfile.ZipFile(path) as z:
            self.assertIsNone(z.testzip())
            name = next(n for n in z.namelist() if n.endswith("Jawaban.json"))
            raw = z.read(name)
            answer = json.loads(raw)
            self.assertEqual(answer["plkb"]["identitas"], obj.identitas)
            self.assertNotIn("riwayat_snapshot_pdf", answer)
            self.assertIn(b"9007199254740993", raw)
            manifest = json.loads(z.read("MANIFEST.json"))
            self.assertEqual(manifest["pengajuan"][0]["sha256_jawaban"], hashlib.sha256(raw).hexdigest())

    def test_bcd_nasional_dibagi_dan_semua_id_berkas_direkonsiliasi(self):
        expected = set()
        for i in range(1, 25):
            obj = self.rs(self.rs_1, versi=i, status=StatusKredensial.values[i % 5])
            expected.add(("KREDENSIAL", str(obj.pk)))
            for _ in range(6):
                self.dok(obj)
        for obj in (self.pratama(self.klinik), self.faskes_baru(self.baru), self.rs(self.rs_2)):
            expected.add(("KREDENSIAL", str(obj.pk)))
        plkb = self.plkb(self.w_b, self.k_b1, "PLKB sintetis")
        expected.add(("PLKB", str(plkb.pk)))
        for kwargs, total in (({"region": self.w_a, "branch": self.k_a1}, 24), ({"region": self.w_a}, 25)):
            scope = self.begin(**kwargs)
            self.assertEqual(scope["jumlah"], total)
            self.build(1)
            _, path = self.save_zip()
            with zipfile.ZipFile(path) as z:
                self.assertEqual(json.loads(z.read("MANIFEST.json"))["filter"]["wilayah"], self.w_a.pk)
                self.assertIsNone(z.testzip())
        inv = self.begin()
        self.assertEqual((inv["jumlah"], inv["jumlah_file"]), (28, 144))
        seen = []
        files = set()
        zip_hashes = {}
        for part in inv["bagian"]:
            self.build(part["nomor"])
            filename, path = self.save_zip()
            self.assertNotIn("PARSIAL", filename)
            zip_hashes[part["nomor"]] = hashlib.sha256(path.read_bytes()).hexdigest()
            with zipfile.ZipFile(path) as z:
                m = json.loads(z.read("MANIFEST.json"))
                self.assertIsNone(z.testzip())
                seen.extend((row["sumber"], row["id"]) for row in m["pengajuan"])
                self.assertTrue(all(row["snapshot_pdf"]["status"] == "TIDAK_TERSEDIA" for row in m["pengajuan"]))
                for f in m["dokumen"]:
                    self.assertNotIn(f["id"], files)
                    files.add(f["id"])
                    self.assertEqual(z.read(f["path"]), BLOCK[:256])
        self.assertEqual((set(seen), len(seen), len(files)), (expected, 28, 144))
        with self.page.expect_download() as event:
            self.page.locator("#ekspor-indeks").click()
        master = json.loads(event.value.path().read_bytes())
        self.assertTrue(master["lengkap"])
        self.assertEqual({(r["sumber"], r["id"]) for r in master["pengajuan_inventaris"]}, expected)
        self.assertEqual({r["nomor"]: r["sha256"] for r in master["bagian"]}, zip_hashes)
        with self.page.expect_download() as event:
            self.page.locator("#ekspor-rekap").click()
        recap = list(csv.DictReader(io.StringIO(event.value.path().read_bytes().decode("utf-8-sig"))))
        self.assertEqual(len(recap), 28)
        self.assertEqual({(r["sumber"], r["id"]) for r in recap}, expected)

    def test_rss_streaming_1_10_20_mib_dan_zip_maks(self):
        fixtures = []
        for mb in (1, 10, 20):
            obj = self.rs(self.rs_1, versi=mb)
            self.dok(obj, mb * MIB)
            fixtures.append((mb, obj))
        for mb, obj in fixtures:
            inv = self.begin(one=obj)
            self.assertEqual(len(inv["bagian"]), 1)
            with ukur_rss() as rss:
                self.build(1)
                filename, path = self.save_zip()
            self.assertNotIn("PARSIAL", filename)
            self.assertLess(path.stat().st_size, 32 * MIB)
            with zipfile.ZipFile(path) as z:
                with z.open(next(n for n in z.namelist() if "/Lampiran/" in n)) as source:
                    self.assertEqual(hashlib.file_digest(source, "sha256").hexdigest(), digest(mb * MIB))
                self.assertIsNone(z.testzip())
            for proses, data in rss.items():
                self.assertGreater(len(data), 2)
                self.assertGreater(min(data), 0)
                print(f"RSS {mb} MiB {proses}: awal={data[0] / MIB:.1f} puncak={max(data) / MIB:.1f} delta={(max(data) - data[0]) / MIB:.1f} MiB")
            # The Django test process includes the loopback emulator and harness, so leave room for jitter.
            if mb == 20:
                self.assertLess(max(rss["server"]) - rss["server"][0], 12 * MIB)
