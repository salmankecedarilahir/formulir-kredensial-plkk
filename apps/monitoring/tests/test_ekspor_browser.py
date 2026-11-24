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
from apps.faskes.models import KantorCabang, Wilayah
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
                if (fault == "sementara" and outer.hits[name] == 1) or (fault == "sementara2" and outer.hits[name] <= 2):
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
        port = server.server_port

        class BlobNotFoundError(Exception):
            pass

        class KlienBlobUji:
            """storage.open() (used by the original Export PDF generator to merge attachments) through the same emulator."""

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def get(self, name, **_):
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                try:
                    conn.request("GET", "/" + name, headers={"Authorization": f"Bearer {TOKEN}", "Accept-Encoding": "identity"})
                    response = conn.getresponse()
                    data = response.read()
                finally:
                    conn.close()
                if response.status == 404:
                    raise BlobNotFoundError(name)
                if response.status != 200:
                    raise RuntimeError(f"HTTP {response.status}")
                return type("Hasil", (), {"content": data})()

        for model in (Dokumen, ExportPDF, PDFBertandaTangan):
            self.enterContext(patch.object(model._meta.get_field("file"), "storage",
                                           PenyimpananBlobPrivat(pabrik_klien=KlienBlobUji)))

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
                                                           KredensialPLKB.objects.all(), Dokumen.objects.all(),
                                                           ExportPDF.objects.all(), PDFBertandaTangan.objects.all())]

    def pantau(self):
        """Record every browser download and every inventory request; trap any folder-picker call."""
        self.page.evaluate("""window.__pemilihFolder = 0;
            window.showDirectoryPicker = () => { window.__pemilihFolder++; return Promise.reject(new DOMException('uji', 'AbortError')); }; 0;""")
        if getattr(self, "_dipantau", None) is self.page:
            return
        self._dipantau = self.page
        self.downloads, self.permohonan = [], []
        self.page.on("download", lambda d: self.downloads.append(d))
        self.page.on("request", lambda r: self.permohonan.append(r.url) if "/download-semua-formulir/mulai/" in r.url else None)

    def buka_kanwil(self):
        self.page.goto(self.live_server_url + reverse("monitoring:ekspor_semua"))
        self.page.wait_for_function("() => [...document.querySelectorAll('[data-aksi=unduh]')].every(b => !b.disabled)")
        self.pantau()

    def unduh_kanwil(self, wilayah, *, unduhan=1, timeout=120000):
        """One click on the Kanwil's button; wait until the page is idle again and for the expected download count."""
        sebelum = len(self.downloads)
        row = self.page.locator(f'tr[data-wilayah="{wilayah.pk}"]')
        row.locator("[data-aksi=unduh]").click()
        self.page.wait_for_function("() => [...document.querySelectorAll('[data-aksi=unduh]')].every(b => !b.disabled)",
                                    timeout=timeout)
        for _ in range(100):
            if len(self.downloads) >= sebelum + unduhan:
                break
            self.page.wait_for_timeout(100)
        self.page.wait_for_timeout(300)
        self.assertEqual(len(self.downloads), sebelum + unduhan,
                         ([d.suggested_filename for d in self.downloads], row.locator(".status-unduhan").text_content()))
        return row.locator(".status-unduhan").text_content(), self.downloads[sebelum:]

    @staticmethod
    def isi_zip(path, top):
        with zipfile.ZipFile(path) as z:
            assert z.testzip() is None  # CRC-32 of every entry
            names = z.namelist()
            manifest = json.loads(z.read(f"{top}/MANIFEST.json"))
            files = {n: z.read(n) for n in names if not n.endswith("/") and not n.startswith(f"{top}/MANIFEST")}
        return names, manifest, files

    def sha_audit(self):
        from apps.monitoring.models import LogEksporMonitoring

        return self.db(lambda: list(LogEksporMonitoring.objects.filter(aksi="HASIL_BROWSER", rincian__bagian=0)
                                    .order_by("pk").values_list("hasil", "rincian")))

    def test_kanwil_satu_zip_lengkap_struktur_semua_status_lewat_proxy_vercel(self):
        from datetime import timedelta

        from apps.monitoring.ekspor_data import BATAS_OPERASIONAL

        self.user.username = "plkkmonitor"
        self.user.save(update_fields=["username"])
        for i in range(9):
            Wilayah.objects.create(nama=f"Kanwil Uji {i}")
        with patch("django.utils.timezone.now", return_value=BATAS_OPERASIONAL - timedelta(minutes=1)):
            lama = self.rs(self.rs_2)
            lama_file = self.dok(lama)
        with patch("django.utils.timezone.now", return_value=BATAS_OPERASIONAL):
            draft = self.rs(self.rs_1)
        IdentitasPLKK.objects.create(kredensial=draft, alamat="Alamat Draft Kanwil Sintetis")
        ulang = self.rs(self.rs_1, versi=2, status=StatusKredensial.COMPLETED)
        ttd = self.rs(self.rs_1, versi=3, status=StatusKredensial.WAITING_SIGNED_DOCUMENT)
        siap = self.rs(self.rs_1, versi=4, status=StatusKredensial.READY_FOR_EXPORT)
        diisi = self.rs(self.rs_1, versi=5, status=StatusKredensial.IN_PROGRESS)
        plkb = self.plkb(self.w_a, self.k_b1, "PLKB Kanwil Sintetis", revisi=1)
        pratama = self.pratama(self.klinik)
        baru = self.faskes_baru(self.baru, status=StatusKredensial.READY_FOR_EXPORT)
        self.dok(draft, size=MIB)
        self.dok(draft, size=300)
        Dokumen.objects.create(kredensial=draft, jenis="SIP", nama_file_asli="Dokumen Sintetis Office", tipe_file="PDF",
                               **self.record(512, None, ext="docx"))
        self.dok(pratama, size=700)
        pdf = ExportPDF.objects.create(kredensial=ttd, versi=1, nilai_a=1, nilai_b=1, nilai_c=1, nilai_berbobot_a=4,
                                       nilai_berbobot_b=3, nilai_berbobot_c=2, total_nilai_akhir=9, persentase_exact="1/2",
                                       persentase_tampil="50%", kategori="C", nama_file="formulir.pdf", snapshot={},
                                       jumlah_halaman=1, **self.record(2048, None, "generated_pdf"))
        PDFBertandaTangan.objects.create(export=pdf, revisi=1, nama_file_asli="ttd.pdf", jumlah_halaman=1,
                                        jumlah_halaman_sesuai=True, **self.record(4096, None, "signed_pdf"))
        kosong = Wilayah.objects.get(nama="Kanwil Uji 0")
        sebelum = self.snapshot_data()
        self.enterContext(self.settings(PLKK_MAINTENANCE_MODE=True))
        base, _ = self.proxy_vercel({})  # every response chunked + gzip, without Content-Length (as on Vercel)
        with patch.object(type(self), "live_server_url", base):
            self.open_browser()
            self.page.get_by_role("link", name="Download Semua Formulir", exact=True).click()
            self.page.wait_for_function("() => [...document.querySelectorAll('[data-aksi=unduh]')].every(b => !b.disabled)")
            self.pantau()
            self.assertEqual(self.page.locator("[data-aksi=unduh]").count(), 11)
            self.assertEqual(self.page.locator("#ekspor-kanwil thead th").all_text_contents(),
                             ["Kanwil", "Jumlah Formulir", "Jumlah Kantor Cabang", "Download"])
            status_a, (zip_a,) = self.unduh_kanwil(self.w_a)
            status_b, (zip_b,) = self.unduh_kanwil(self.w_b)
            status_k, (zip_k,) = self.unduh_kanwil(kosong)
        self.assertEqual(self.page.evaluate("window.__pemilihFolder"), 0)
        self.assertEqual(len(self.permohonan), 3)  # one inventory request per click
        self.assertEqual([d.suggested_filename for d in (zip_a, zip_b, zip_k)],
                         ["KANWIL-KANWIL-UJI-A.zip", "KANWIL-KANWIL-UJI-B.zip", "KANWIL-Kanwil-Uji-0.zip"])
        top = "KANWIL-KANWIL-UJI-A"
        names, manifest, files = self.isi_zip(zip_a.path(), top)
        self.assertTrue(all(n.startswith(f"{top}/") for n in names))
        self.assertTrue({f"{top}/", f"{top}/KC-CABANG-UJI-A1/", f"{top}/KC-CABANG-UJI-A2/", f"{top}/KC-BELUM-TERPETAKAN/"} <= set(names))
        self.assertFalse(any("BAGIAN" in n for n in names))
        pdfs = {n: f for n, f in files.items() if "/FORMULIR-" in n}
        self.assertEqual(sorted(n.rsplit("/", 1)[1] for n in pdfs), sorted(
            f"FORMULIR-{s}.pdf" for s in ("DRAFT", "SELESAI", "MENUNGGU-TTD", "SIAP-TTD", "SEDANG-DIISI", "SEDANG-DIISI")))
        from pypdf import PdfReader

        teks = {}
        for n, raw in pdfs.items():
            teks[n] = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(raw)).pages)
            # Original Export PDF generator/template per form type; never the old generic copy layout.
            self.assertRegex(teks[n], r"^Formulir (Kredensial PLKK Rumah Sakit|Kredensialing PLKK Pratama|Penilaian Kredensial PLKB)")
            self.assertNotIn("SALINAN", teks[n])
        self.assertTrue(any("Alamat Draft Kanwil Sintetis" in t for n, t in teks.items() if n.endswith("DRAFT.pdf")))
        self.assertTrue(any(f"-ID-{ulang.pk}-PENGAJUAN-2/" in n for n in pdfs))
        self.assertTrue(any(n.startswith(f"{top}/KC-BELUM-TERPETAKAN/PLKB-") and f"-ID-{plkb.pk}" in n for n in pdfs))
        lampiran = [n for n in files if "/LAMPIRAN/" in n]
        self.assertEqual(len(lampiran), 3)
        self.assertTrue(any(n.endswith(".docx") for n in lampiran))
        self.assertTrue(all(f"-ID-{draft.pk}/LAMPIRAN/" in n for n in lampiran))
        for n in lampiran:
            self.assertEqual(hashlib.sha256(files[n]).hexdigest(), digest(len(files[n])))
        resmi = [n for n in files if "/PDF-RESMI-" in n]
        ditandatangani = [n for n in files if "/PDF-BERTANDA-TANGAN-" in n]
        self.assertEqual((len(resmi), len(ditandatangani)), (1, 1))
        self.assertIn(f"-ID-{ttd.pk}-PENGAJUAN-3/PDF-RESMI-{pdf.pk}-", resmi[0])
        self.assertEqual((len(files[resmi[0]]), len(files[ditandatangani[0]])), (2048, 4096))
        self.assertFalse(any(f"-ID-{lama.pk}/" in n for n in names))
        self.assertNotIn(lama_file.file.name, self.hits)
        self.assertEqual((manifest["hasil"], manifest["jumlah_pengajuan"], manifest["jumlah_file"]), ("LENGKAP", 6, 5))
        self.assertTrue(all(d["hasil"] == "OK" and d["sha256"] == d["sha256_sumber"] for d in manifest["dokumen"]))
        ringkasan = files[f"{top}/RINGKASAN-UNDUHAN.txt"].decode()
        self.assertIn("LENGKAP", ringkasan)
        self.assertIn("11 November 2026 pukul 00.00 WIB", ringkasan)
        self.assertIn("template Export PDF asli aplikasi", ringkasan)
        self.assertNotIn("SALINAN", ringkasan)
        self.assertEqual(manifest["versi"], 3)
        self.assertTrue(all(m["lampiran_pdf"] in ("TERGABUNG", "TIDAK_ADA", "TERPISAH") for m in manifest["pengajuan"]))
        # The draft's synthetic attachments are not real PDFs: its form PDF is the official form alone, and says so.
        self.assertEqual({m["lampiran_pdf"] for m in manifest["pengajuan"] if m["id"] == str(draft.pk)}, {"TERPISAH"})
        self.assertIn("TANPA LAMPIRAN TERGABUNG", ringkasan)
        sha_a = hashlib.sha256(zip_a.path().read_bytes()).hexdigest()
        self.assertIn(f"SHA-256 {sha_a}", status_a)
        self.assertIn("LENGKAP", status_a)
        names_b, manifest_b, files_b = self.isi_zip(zip_b.path(), "KANWIL-KANWIL-UJI-B")
        self.assertEqual(manifest_b["hasil"], "LENGKAP")
        self.assertEqual({n.rsplit("/", 1)[1] for n in files_b if "/FORMULIR-" in n},
                         {"FORMULIR-DRAFT.pdf", "FORMULIR-SIAP-TTD.pdf"})
        self.assertIn("KANWIL-KANWIL-UJI-B/KC-CABANG-UJI-B1/", names_b)
        ids = [m["id"] for m in manifest["pengajuan"] + manifest_b["pengajuan"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(set(ids), {str(o.pk) for o in (draft, ulang, ttd, siap, diisi, plkb, pratama, baru)})
        names_k, manifest_k, _ = self.isi_zip(zip_k.path(), "KANWIL-Kanwil-Uji-0")
        self.assertEqual((manifest_k["hasil"], manifest_k["jumlah_pengajuan"]), ("LENGKAP", 0))
        audit = self.sha_audit()
        self.assertEqual([h for h, _ in audit], ["LENGKAP"] * 3)
        self.assertEqual((audit[0][1]["sha256_zip"], audit[0][1]["byte_zip"], audit[0][1]["unduhan"]),
                         (sha_a, zip_a.path().stat().st_size, "DISERAHKAN"))
        self.assertEqual(self.db(self.snapshot_data), sebelum)
        self.assertFalse(self.app_errors)

    def test_kanwil_terbesar_sintetis_satu_zip_memori_terbatas(self):
        # Largest Production Kanwil (read-only count, 23 Nov 2026): 56 forms, 268 attachments, 243 MB. Use more than that.
        kantor = [self.k_a1, self.k_a2] + [KantorCabang.objects.create(wilayah=self.w_a, nama=f"CABANG BESAR {i}") for i in range(14)]
        total = 0
        for i in range(60):
            obj = self.rs(self.faskes(f"BESAR-{i}", f"RS Besar Sintetis {i}", self.w_a, kantor[i % len(kantor)]),
                          status=StatusKredensial.values[i % 5])
            for j in range(5):
                size = 860 * 1024 + (i * 5 + j) * 1031
                self.dok(obj, size=size)
                total += size
        self.assertGreater(total, 260 * MIB)
        self.open_browser()  # JavaScript heap capped at 64 MiB: the archive cannot be held in JS memory
        self.page.set_default_timeout(600000)
        self.buka_kanwil()
        mulai = time.monotonic()
        with ukur_rss() as rss:
            status, (zip_file,) = self.unduh_kanwil(self.w_a, timeout=600000)
        durasi = time.monotonic() - mulai
        path = zip_file.path()
        self.assertEqual(zip_file.suggested_filename, "KANWIL-KANWIL-UJI-A.zip")
        ukuran = path.stat().st_size
        self.assertGreater(ukuran, total)
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        self.assertIn(f"SHA-256 {sha}", status)
        with zipfile.ZipFile(path) as z:
            self.assertIsNone(z.testzip())
            manifest = json.loads(z.read("KANWIL-KANWIL-UJI-A/MANIFEST.json"))
            lampiran = [n for n in z.namelist() if "/LAMPIRAN/" in n]
            for n in lampiran:
                with z.open(n) as source:
                    data = source.read()
                self.assertEqual(hashlib.sha256(data).hexdigest(), digest(len(data)))
            kc = {n for n in z.namelist() if n.count("/") == 2 and n.endswith("/")}
        self.assertEqual((manifest["hasil"], manifest["jumlah_pengajuan"], manifest["jumlah_file"], len(lampiran)),
                         ("LENGKAP", 60, 300, 300))
        self.assertEqual(len(kc), 16)  # every master KC of the Kanwil
        self.assertEqual(self.sha_audit()[-1][1]["sha256_zip"], sha)
        print(f"ZIP Kanwil besar: {ukuran / MIB:.1f} MiB, {len(lampiran)} lampiran, {durasi:.0f} dtk; RSS browser puncak "
              f"{max(rss['browser']) / MIB:.0f} MiB (awal {rss['browser'][0] / MIB:.0f} MiB); server delta "
              f"{(max(rss['server']) - rss['server'][0]) / MIB:.1f} MiB")
        self.assertFalse(self.app_errors)

    def test_kanwil_tidak_lengkap_tidak_diunduh_otomatis_lalu_coba_lagi(self):
        obj = self.pratama(self.klinik)
        utuh = self.dok(obj, size=1000)
        hilang = self.dok(obj, size=2000, fault="hilang")
        putus = self.dok(obj, size=3000, fault="sementara2")  # fails twice, succeeds in the final retry round
        self.open_browser()
        self.buka_kanwil()
        status, unduhan = self.unduh_kanwil(self.w_b, unduhan=0)
        self.assertIn("TIDAK LENGKAP", status)
        self.assertIn("FILE_HILANG", status)
        self.assertEqual(self.hits[putus.file.name], 3)
        link = self.page.locator(f'tr[data-wilayah="{self.w_b.pk}"] .simpan-zip')
        self.assertEqual(link.text_content(), "Simpan ZIP TIDAK LENGKAP")
        with self.page.expect_download() as event:
            link.click()
        self.assertEqual(event.value.suggested_filename, "KANWIL-KANWIL-UJI-B-TIDAK-LENGKAP.zip")
        names, manifest, files = self.isi_zip(event.value.path(), "KANWIL-KANWIL-UJI-B")
        self.assertEqual((manifest["hasil"], manifest["file_gagal"]), ("PARSIAL", 1))
        self.assertEqual({d["id"]: d["hasil"] for d in manifest["dokumen"]}, {utuh.pk: "OK", hilang.pk: "GAGAL", putus.pk: "OK"})
        self.assertIn("ITEM YANG GAGAL", files["KANWIL-KANWIL-UJI-B/RINGKASAN-UNDUHAN.txt"].decode())
        self.assertEqual([(h, r.get("unduhan")) for h, r in self.sha_audit()], [("PARSIAL", None)])
        # The missing file becomes available: one more click produces the complete, normally downloaded ZIP.
        self.blobs[hilang.file.name] = (2000, None)
        self.assertEqual(self.page.locator(f'tr[data-wilayah="{self.w_b.pk}"] [data-aksi=unduh]').text_content(), "Coba lagi")
        status, (zip_file,) = self.unduh_kanwil(self.w_b)
        self.assertEqual(zip_file.suggested_filename, "KANWIL-KANWIL-UJI-B.zip")
        self.assertIn("LENGKAP", status)
        self.assertEqual(self.isi_zip(zip_file.path(), "KANWIL-KANWIL-UJI-B")[1]["hasil"], "LENGKAP")
        self.assertFalse(self.app_errors)

    def test_kanwil_kuota_sesi_dan_csrf_tanpa_zip(self):
        from datetime import timedelta

        from django.utils import timezone

        from apps.monitoring import ekspor_views, kuota_ekspor

        self.user.username = "plkkmonitor"
        self.user.save(update_fields=["username"])
        obj = self.pratama(self.klinik)
        for _ in range(3):
            self.dok(obj, size=500)
        asli = kuota_ekspor.reservasi_byte
        state = {"panggilan": 0}

        def reservasi(akun_id, job, ukuran):
            state["panggilan"] += 1
            if state["panggilan"] > 2:
                return kuota_ekspor.Ditolak("KUOTA_BYTE_AKUN", timezone.now() + timedelta(minutes=40))
            return asli(akun_id, job, ukuran)

        self.open_browser()
        self.buka_kanwil()
        with patch.object(ekspor_views.kuota_ekspor, "reservasi_byte", side_effect=reservasi):
            status, _ = self.unduh_kanwil(self.w_b, unduhan=0)
        self.assertIn("Batas unduhan akun tercapai", status)
        self.assertTrue(self.page.locator(f'tr[data-wilayah="{self.w_b.pk}"] .simpan-zip').is_hidden())
        self.assertEqual([h for h, _ in self.sha_audit()], ["GAGAL"])
        for maintenance in (True, False):
            with self.subTest(maintenance=maintenance), self.settings(PLKK_MAINTENANCE_MODE=maintenance):
                self.buka_kanwil()
                self.page.evaluate("document.querySelector('#ekspor-form [name=csrfmiddlewaretoken]').value = 'x'.repeat(64)")
                status, _ = self.unduh_kanwil(self.w_b, unduhan=0)
                self.assertIn("Sesi Monitoring berakhir atau izin berubah", status)
                self.buka_kanwil()
                self.page.context.clear_cookies()
                status, _ = self.unduh_kanwil(self.w_b, unduhan=0)
                self.assertIn("Sesi Monitoring berakhir atau izin berubah", status)
                self.page.goto(self.live_server_url + reverse("monitoring:masuk"))
                self.page.locator("#id_username").fill(self.user.username)
                self.page.locator("#id_password").fill(SANDI_UJI)
                self.page.get_by_role("button", name="Masuk").click()
                self.page.get_by_role("heading", name="Monitoring Nasional").wait_for()
        self.assertEqual(self.downloads, [])
        self.assertFalse(self.app_errors)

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
