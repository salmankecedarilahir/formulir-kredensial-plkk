"""Opt-in Playwright against isolated Django test DB and a loopback private Blob emulator."""

import csv
import gzip
import hashlib
import http.client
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
from urllib.parse import parse_qs, urlparse

from django.contrib.auth.models import Permission
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings
from django.urls import reverse

from apps.documents import streaming
from apps.documents.models import Dokumen
from apps.documents.storage import PenyimpananBlobPrivat
from apps.faskes.models import Wilayah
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

        def internal_target(name, token, **kwargs):
            official = urlparse(real_target(name, token, **kwargs))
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

    def record(self, size, fault, folder="legalitas/sip", ext="pdf"):
        self.sequence += 1
        name = f"{folder}/{self.sequence:032x}.{ext}"
        self.blobs[name] = (size, fault)
        return {"file": name, "ukuran_byte": size, "sha256": digest(size)}

    def dok(self, obj, size=256, fault=None):
        return Dokumen.objects.create(kredensial=obj, jenis="SIP", nama_file_asli="..\\../../CON.pdf", tipe_file="PDF",
                                      **self.record(size, fault))

    @staticmethod
    def db(fn):
        # Playwright's sync API runs an event loop in this thread; Django ORM calls go through a worker thread.
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(1) as pool:
            return pool.submit(fn).result()

    @staticmethod
    def snapshot_data():
        from apps.kredensial.models import Kredensial
        from apps.plkb.models import KredensialPLKB

        return [list(qs.order_by("pk").values()) for qs in (Kredensial.objects.all(), IdentitasPLKK.objects.all(),
                                                           KredensialPLKB.objects.all(), Dokumen.objects.all())]

    def pantau(self):
        """Record every browser download and every inventory request; trap any folder-picker call."""
        self.downloads, self.permohonan, self.daftar_bagian = [], [], []
        self.page.evaluate("""window.__pemilihFolder = 0;
            window.showDirectoryPicker = () => { window.__pemilihFolder++; return Promise.reject(new DOMException('uji', 'AbortError')); }; 0;""")
        if getattr(self, "_dipantau", None) is self.page:
            return
        self._dipantau = self.page
        self.page.on("download", lambda d: self.downloads.append(d))
        self.page.on("request", lambda r: self.permohonan.append(r.url) if "/download-semua-formulir/mulai/" in r.url else
                     self.daftar_bagian.append(parse_qs(urlparse(r.url).query)["bagian"][0])
                     if "/ekspor/data/" in r.url and "file=" not in r.url and "anggota=" not in r.url else None)

    def tunggu_pesan(self, teks, timeout=120000):
        self.page.wait_for_function("t => document.querySelector('#ekspor-pesan').textContent.includes(t)", arg=teks,
                                    timeout=timeout)
        return self.page.locator("#ekspor-pesan").text_content()

    def tunggu_unduhan(self, jumlah):
        for _ in range(600):
            if len(self.downloads) >= jumlah:
                break
            self.page.wait_for_timeout(100)
        self.page.wait_for_timeout(300)
        self.assertEqual(len(self.downloads), jumlah, [d.suggested_filename for d in self.downloads])

    def semua_sekali_klik(self, *, selesai=True):
        self.pantau()
        with self.page.expect_response(lambda r: "/download-semua-formulir/mulai/" in r.url) as begin:
            self.page.get_by_role("button", name="Download Semua Formulir (ZIP)").click()
        job = begin.value.json() if begin.value.ok else None
        if selesai:
            text = self.tunggu_pesan("Selesai.")
            self.assertIn("tidak dapat memastikan file sudah tersimpan", text)
            self.tunggu_unduhan(len(job["bagian"]))
            self.assertEqual(self.page.evaluate("window.__pemilihFolder"), 0)
            self.assertEqual(len(self.permohonan), 1)
            self.assertFalse(self.page.locator("#ekspor-lanjut").is_visible())
        return job, sorted(self.downloads, key=lambda d: d.suggested_filename)

    def formulir_kecil(self, jumlah, file_per_formulir=1):
        for i in range(jumlah):
            obj = self.rs(self.rs_1, versi=i + 1, status=StatusKredensial.values[i % 5])
            for _ in range(file_per_formulir):
                self.dok(obj, size=300 + i)

    def buka_semua(self):
        self.page.goto(self.live_server_url + reverse("monitoring:ekspor_semua"))
        self.page.get_by_role("button", name="Download Semua Formulir (ZIP)").wait_for()
        self.page.wait_for_function("() => !document.querySelector('#ekspor-form button').disabled")

    def test_satu_zip_tanpa_maintenance_langsung_terunduh(self):
        for i in range(9):
            Wilayah.objects.create(nama=f"Kanwil Uji {i}")
        self.formulir_kecil(1)
        self.open_browser()
        self.buka_semua()
        self.assertEqual(self.page.locator("#ekspor-izin-unduhan").count(), 0)
        job, (download,) = self.semua_sekali_klik()
        self.assertEqual(len(job["bagian"]), 1)
        self.assertEqual(download.suggested_filename, "FORMULIR-PLKK-BAGIAN-001.zip")
        with zipfile.ZipFile(download.path()) as z:
            self.assertIsNone(z.testzip())
            names = z.namelist()
            manifest = json.loads(z.read("DOWNLOAD-SEMUA-FORMULIR-PLKK/RINGKASAN-BAGIAN-001/MANIFEST.json"))
        self.assertEqual(manifest["hasil"], "LENGKAP")
        self.assertEqual(len([p for p in names if p.count("/") == 2 and p.endswith("/")]), 11)
        self.assertEqual(len([p for p in names if "/LAMPIRAN/" in p]), 1)
        self.assertEqual(len([p for p in names if "/FORMULIR-ISIAN-DRAFT.pdf" in p]), 1)
        self.assertIn("1 ZIP dibuat dan diserahkan ke browser", self.page.locator("#ekspor-pesan").text_content())
        self.assertFalse(self.app_errors)

    def test_lanjutkan_dan_unduh_ulang_tanpa_duplikasi_lewat_proxy_vercel(self):
        from apps.monitoring.models import LogEksporMonitoring

        for i in range(9):
            Wilayah.objects.create(nama=f"Kanwil Uji {i}")
        self.formulir_kecil(12)
        base, _ = self.proxy_vercel({})  # every response chunked + gzip, without Content-Length
        with patch.object(type(self), "live_server_url", base):
            self.open_browser()
            self.buka_semua()
            # Simulate a browser that silently drops the automatic download of part 2 (as Chromium does when the site
            # is not allowed to download several files), while the page's click() call itself succeeds.
            self.page.evaluate("""const klikAsli = HTMLAnchorElement.prototype.click;
                window.__dibuang = [];
                HTMLAnchorElement.prototype.click = function () {
                  if (this.download === 'FORMULIR-PLKK-BAGIAN-002.zip' && !window.__dibuang.length) {
                    window.__dibuang.push(this.download); return; }
                  return klikAsli.call(this); }; 0;""")
            terputus = {"n": 0}

            def putus(route):
                terputus["n"] += 1
                route.abort("connectionreset")

            # Part 3 cannot be listed (network failure on the first try and its single retry): the run must stop there.
            def daftar_bagian_3(url):
                return "/ekspor/data/" in url and "bagian=3" in url and "file=" not in url and "anggota=" not in url

            self.page.route(daftar_bagian_3, putus)
            job, _ = self.semua_sekali_klik(selesai=False)
            parts = len(job["bagian"])
            self.assertGreaterEqual(parts, 3)
            text = self.tunggu_pesan("belum.")
            self.assertIn("Koneksi ke server terputus", text)
            self.assertIn(f"2/{parts} ZIP sudah diserahkan ke browser", text)
            self.assertEqual(terputus["n"], 2)
            self.tunggu_unduhan(1)  # part 2 was dropped by the "browser"
            self.assertTrue(self.page.locator("#ekspor-lanjut").is_visible())
            self.assertIn("diserahkan ke browser", self.page.locator("#ekspor-bagian li").nth(1).text_content())
            self.page.unroute(daftar_bagian_3, putus)
            self.page.locator("#ekspor-lanjut").click()
            self.tunggu_pesan("Selesai.")
            self.tunggu_unduhan(parts - 1)
            self.assertEqual(self.page.evaluate("window.__dibuang"), ["FORMULIR-PLKK-BAGIAN-002.zip"])
            # Recovery for the dropped part: rebuild only that part, from the same inventory.
            self.page.get_by_role("button", name="Unduh ulang bagian 2").click()
            self.tunggu_unduhan(parts)
            self.page.wait_for_function("() => !document.querySelector('#ekspor-form button').disabled")
            self.assertIn("Selesai.", self.page.locator("#ekspor-pesan").text_content())
            names = [d.suggested_filename for d in self.downloads]
            self.assertEqual(sorted(names), [f"FORMULIR-PLKK-BAGIAN-{i:03d}.zip" for i in range(1, parts + 1)])
            self.assertEqual(len(self.permohonan), 1)
            # Part 1 and 2 were listed once by the first run, 3 twice (failure) then once on resume, 2 once more on recovery.
            self.assertEqual(self.daftar_bagian.count("1"), 1)
            self.assertEqual(self.daftar_bagian.count("2"), 2)
            seen = []
            for d in self.downloads:
                with zipfile.ZipFile(d.path()) as z:
                    self.assertIsNone(z.testzip())
                    nomor = int(d.suggested_filename[-7:-4])
                    m = json.loads(z.read(f"DOWNLOAD-SEMUA-FORMULIR-PLKK/RINGKASAN-BAGIAN-{nomor:03d}/MANIFEST.json"))
                    self.assertEqual(m["hasil"], "LENGKAP")
                    for f in m["dokumen"]:
                        self.assertEqual(hashlib.sha256(z.read(f["path"])).hexdigest(), f["sha256_sumber"])
                        seen.append(f["id"])
            self.assertEqual(len(seen), len(set(seen)))
            self.assertEqual(len(seen), 12)
            diserahkan = self.db(lambda: LogEksporMonitoring.objects.filter(
                aksi="HASIL_BROWSER", rincian__unduhan="DISERAHKAN").count())
            self.assertEqual(diserahkan, parts + 1)
        self.assertFalse(self.app_errors)

    def test_kuota_429_menghentikan_tanpa_zip_parsial_lalu_lanjutkan(self):
        from datetime import timedelta

        from django.utils import timezone

        from apps.monitoring import ekspor_views, kuota_ekspor
        from apps.monitoring.models import BagianEksporMonitoring

        self.formulir_kecil(12)
        asli = kuota_ekspor.reservasi_byte
        state = {"tolak": True, "panggilan": 0}

        def reservasi(akun_id, job, ukuran):
            state["panggilan"] += 1
            pertama = BagianEksporMonitoring.objects.get(ekspor=job, nomor=1)
            if state["tolak"] and state["panggilan"] > pertama.jumlah + pertama.jumlah_file:
                return kuota_ekspor.Ditolak("KUOTA_BYTE_AKUN", timezone.now() + timedelta(minutes=40))
            return asli(akun_id, job, ukuran)

        self.enterContext(patch.object(ekspor_views.kuota_ekspor, "reservasi_byte", side_effect=reservasi))
        self.open_browser()
        self.buka_semua()
        job, _ = self.semua_sekali_klik(selesai=False)
        text = self.tunggu_pesan("belum.")
        self.assertIn("Batas unduhan akun tercapai", text)
        self.assertIn("Lanjutkan Unduhan", text)
        self.tunggu_unduhan(1)
        self.assertEqual(self.downloads[0].suggested_filename, "FORMULIR-PLKK-BAGIAN-001.zip")
        self.assertTrue(self.page.locator("#ekspor-lanjut").is_visible())
        state["tolak"] = False
        self.page.locator("#ekspor-lanjut").click()
        self.tunggu_pesan("Selesai.")
        self.tunggu_unduhan(len(job["bagian"]))
        self.assertFalse(any("PARSIAL" in d.suggested_filename for d in self.downloads))
        self.assertEqual(len(self.permohonan), 1)
        self.assertFalse(self.app_errors)

    def test_sesi_berakhir_dan_csrf_salah_maintenance_on_off(self):
        self.user.username = "plkkmonitor"
        self.user.save(update_fields=["username"])
        self.formulir_kecil(1)
        self.open_browser()
        for maintenance in (True, False):
            with self.subTest(maintenance=maintenance), self.settings(PLKK_MAINTENANCE_MODE=maintenance):
                self.buka_semua()
                self.page.evaluate("document.querySelector('#ekspor-form [name=csrfmiddlewaretoken]').value = 'x'.repeat(64)")
                self.semua_sekali_klik(selesai=False)
                self.assertIn("Sesi Monitoring berakhir atau izin berubah", self.tunggu_pesan("Masuk kembali"))
                self.buka_semua()
                self.page.context.clear_cookies()
                self.semua_sekali_klik(selesai=False)
                self.assertIn("Sesi Monitoring berakhir atau izin berubah", self.tunggu_pesan("Masuk kembali"))
                self.assertFalse(self.page.locator("#ekspor-lanjut").is_visible())
                self.assertEqual(self.downloads, [])
                self.page.goto(self.live_server_url + reverse("monitoring:masuk"))
                self.page.locator("#id_username").fill(self.user.username)
                self.page.locator("#id_password").fill(SANDI_UJI)
                self.page.get_by_role("button", name="Masuk").click()
                self.page.get_by_role("heading", name="Monitoring Nasional").wait_for()
        self.assertFalse(self.app_errors)

    def test_satu_tombol_salinan_pdf_zip_berbagian_dan_fallback(self):
        self.user.username = "plkkmonitor"
        self.user.save(update_fields=["username"])
        for i in range(9):
            Wilayah.objects.create(nama=f"Kanwil Uji {i}")
        from datetime import timedelta

        from apps.monitoring.ekspor_data import BATAS_OPERASIONAL
        from pypdf import PdfReader

        with patch("django.utils.timezone.now", return_value=BATAS_OPERASIONAL - timedelta(minutes=1)):
            old = self.rs(self.rs_2)
            old_file = self.dok(old)
        with patch("django.utils.timezone.now", return_value=BATAS_OPERASIONAL):
            draft = self.rs(self.rs_1)
        IdentitasPLKK.objects.create(kredensial=draft, alamat="Alamat Draft Browser Sintetis")
        self.rs(self.rs_1, versi=2, status=StatusKredensial.COMPLETED)
        self.rs(self.rs_1, versi=3, status=StatusKredensial.WAITING_SIGNED_DOCUMENT)
        self.pratama(self.klinik)
        self.faskes_baru(self.baru, status=StatusKredensial.READY_FOR_EXPORT)
        self.plkb(self.w_a, self.k_b1, "PLKB Browser Uji", revisi=1)
        self.dok(draft, size=20 * MIB)
        self.dok(draft, size=20 * MIB)
        self.dok(draft, fault="hilang")
        # Simulate an imported file whose old type marker falls back to PDF.
        Dokumen.objects.create(kredensial=draft, jenis="SIP", nama_file_asli="Dokumen Sintetis Office",
                               tipe_file="PDF", **self.record(512, None, ext="docx"))
        self.enterContext(self.settings(PLKK_MAINTENANCE_MODE=True))
        sebelum = self.snapshot_data()
        self.open_browser()
        self.page.get_by_role("link", name="Download Semua Formulir", exact=True).click()
        self.assertTrue(self.page.locator("#ekspor-izin-unduhan").is_visible())
        job, downloads = self.semua_sekali_klik()
        self.assertEqual(job["jumlah"], 6)
        self.assertEqual(job["pra_operasional"]["jumlah"], 1)
        self.assertEqual(job["jumlah_file"], 4)
        self.assertGreater(len(job["bagian"]), 1)
        self.assertEqual(len(downloads), len(job["bagian"]))
        self.assertEqual(self.db(self.snapshot_data), sebelum)
        names, pdfs, files, partial = [], [], [], []
        for part, download in zip(job["bagian"], downloads):
            number = part["nomor"]
            self.assertRegex(download.suggested_filename, rf"^FORMULIR-PLKK-BAGIAN-{number:03d}(-PARSIAL)?\.zip$")
            with zipfile.ZipFile(download.path()) as archive:
                self.assertIsNone(archive.testzip())
                names.extend(archive.namelist())
                metadata = f"DOWNLOAD-SEMUA-FORMULIR-PLKK/RINGKASAN-BAGIAN-{number:03d}"
                manifest = json.loads(archive.read(f"{metadata}/MANIFEST.json"))
                summary = archive.read(f"{metadata}/RINGKASAN.txt").decode()
                self.assertIn(manifest["hasil"], summary)
                self.assertIn("11 November 2026 pukul 00.00 WIB", summary)
                partial.append(manifest["hasil"])
                for p in archive.namelist():
                    if "/FORMULIR-ISIAN-" in p:
                        r = PdfReader(io.BytesIO(archive.read(p)))
                        text = "\n".join(page.extract_text() for page in r.pages)
                        self.assertIn("SALINAN ISIAN — BELUM DIVERIFIKASI", text)
                        pdfs.append(text)
                    if "/LAMPIRAN/" in p:
                        raw = archive.read(p)
                        self.assertEqual(hashlib.sha256(raw).hexdigest(), digest(len(raw)))
                        files.append(len(raw))
        self.assertEqual(self.app_errors, [])
        self.assertEqual(len(set(names)), len(names))
        self.assertEqual(len([p for p in names if p.count("/") == 2 and p.endswith("/")]), 11)
        self.assertEqual(len(pdfs), job["jumlah"])
        self.assertFalse(any(f"-ID-{old.pk}/" in p for p in names))
        self.assertNotIn(old_file.file.name, self.hits)
        self.assertTrue(any("Alamat Draft Browser Sintetis" in t for t in pdfs))
        self.assertTrue(any("/PENGECUALIAN-CABANG/" in p for p in names))
        self.assertEqual(files, [20 * MIB, 20 * MIB, 512])
        self.assertTrue(any(p.endswith(".docx") for p in names))
        self.assertIn("PARSIAL", partial)
        self.assertIn("LENGKAP", partial)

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

    def proxy_vercel(self, modes):
        """Loopback proxy in front of the live server that behaves like Vercel: the body is buffered and re-sent chunked,
        without Content-Length, optionally gzip-encoded. `modes` maps an attachment size to a post-server mutation."""
        upstream = urlparse(self.live_server_url)
        hits = {}

        class Proxy(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_):
                pass

            def forward(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else None
                conn = http.client.HTTPConnection(upstream.hostname, upstream.port, timeout=60)
                skip = {"connection", "keep-alive", "accept-encoding", "content-length", "transfer-encoding"}
                headers = {k: v for k, v in self.headers.items() if k.lower() not in skip}
                conn.request(self.command, self.path, body=body, headers=headers)
                response = conn.getresponse()
                try:
                    data = response.read()
                except http.client.IncompleteRead as exc:  # server-side truncation stays truncated
                    data = exc.partial
                conn.close()
                is_file = "file" in parse_qs(urlparse(self.path).query) and response.status == 200
                mode = modes.get(len(data), "gzip") if is_file else "gzip"
                hits[len(data)] = hits.get(len(data), 0) + (1 if is_file else 0)
                if mode == "potong":
                    data = data[:-1000]
                elif mode == "lebih":
                    data += b"x" * 1000
                elif mode == "rusak":
                    data = data[:100] + bytes([data[100] ^ 0xFF]) + data[101:]
                self.send_response(response.status)
                for key, value in response.getheaders():
                    if key.lower() not in {"content-length", "connection", "transfer-encoding", "content-encoding"}:
                        self.send_header(key, value)
                if mode == "cl_salah":  # framed correctly, but one byte short of the inventory size
                    data = data[:-1]
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                if mode in ("gzip", "gzip_cl"):
                    data = gzip.compress(data, compresslevel=1)
                    self.send_header("Content-Encoding", "gzip")
                if mode == "gzip_cl":  # Content-Length of the encoded transfer, not of the file
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                self.send_header("Transfer-Encoding", "chunked")
                self.send_header("Connection", "close")
                self.end_headers()
                if mode == "putus" or (mode == "putus_sekali" and hits[len(data)] == 1):
                    half = data[:len(data) // 2]
                    self.wfile.write(b"%x\r\n%s\r\n" % (len(half), half))
                    self.wfile.flush()
                    self.connection.shutdown(2)  # abrupt close: no terminating chunk
                    return
                for i in range(0, len(data), 64 * 1024):
                    piece = data[i:i + 64 * 1024]
                    self.wfile.write(b"%x\r\n%s\r\n" % (len(piece), piece))
                self.wfile.write(b"0\r\n\r\n")

            do_GET = do_POST = forward

        server = ThreadingHTTPServer(("localhost", 0), Proxy)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://localhost:{server.server_port}", hits

    def test_vercel_chunked_gzip_tanpa_content_length_dan_validasi_byte_hash(self):
        cases = {  # size: (proxy mode, expected manifest result)
            1 * MIB: ("gzip", None), 10 * MIB: ("chunked", None), 20 * MIB: ("gzip_cl", None), 4096: ("asli", None),
            5000: ("potong", "STREAM_TERPOTONG"), 6000: ("lebih", "BATAS_BYTE"), 7000: ("rusak", "HASH_TIDAK_COCOK"),
            8000: ("putus_sekali", None), 9000: ("putus", "STREAM_TERPUTUS"), 10000: ("cl_salah", "RESPONS_TIDAK_VALID"),
        }
        besar = self.rs(self.rs_1, versi=1)
        self.dok(besar, 20 * MIB)
        sedang = self.rs(self.rs_1, versi=2)
        self.dok(sedang, 10 * MIB)
        self.dok(sedang, 1 * MIB)
        kecil = self.rs(self.rs_2, versi=1)
        for size in (4096, 5000, 6000, 7000, 8000, 9000, 10000):
            self.dok(kecil, size)
        modes = {size: mode for size, (mode, _) in cases.items() if mode != "asli"}
        base, hits = self.proxy_vercel(modes)
        with patch.object(type(self), "live_server_url", base):
            inv = self.begin()
            self.assertEqual((inv["jumlah"], inv["jumlah_file"]), (3, 10))
            docs, per_part = {}, {}
            self.page.set_default_timeout(90000)  # the Python proxy buffers and gzips up to 20 MiB per response
            for part in inv["bagian"]:
                self.build(part["nomor"])
                filename, path = self.save_zip()
                with zipfile.ZipFile(path) as z:
                    self.assertIsNone(z.testzip())
                    manifest = json.loads(z.read("MANIFEST.json"))
                    per_part[part["nomor"]] = ("PARSIAL" in filename, manifest["file_gagal"])
                    for d in manifest["dokumen"]:
                        docs[d["byte_sumber"]] = d
                        if d["hasil"] == "OK":
                            raw = z.read(d["path"])
                            self.assertEqual(len(raw), d["byte_sumber"])
                            self.assertEqual(hashlib.sha256(raw).hexdigest(), d["sha256_sumber"])
                            self.assertEqual(d["verifikasi"], "COCOK_DENGAN_HASH_SUMBER")
                    jawaban = [n for n in z.namelist() if n.endswith("Jawaban.json")]
                    self.assertTrue(jawaban and all(json.loads(z.read(n)) for n in jawaban))
        for size, (mode, galat) in cases.items():
            with self.subTest(size=size, mode=mode):
                self.assertEqual(docs[size]["hasil"], "OK" if galat is None else "GAGAL")
                self.assertEqual(docs[size].get("galat"), galat)
        self.assertEqual(hits[8000], 2)  # first attempt cut off, one retry succeeded
        self.assertEqual(hits[9000], 2)  # retried once, then reported
        self.assertEqual(hits[5000], 2)  # truncation is retryable
        self.assertEqual(sorted(per_part.values()).count((False, 0)), len(per_part) - 1)
        self.assertIn((True, 5), per_part.values())
        self.assertFalse(self.app_errors)
