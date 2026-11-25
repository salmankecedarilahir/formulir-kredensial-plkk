"""Uji browser sungguhan (Chromium/Playwright, opt-in PLKK_UJI_BROWSER=1): Content-Security-Policy baru tidak merusak JavaScript.

Setiap halaman dicatat: pelanggaran CSP (event `securitypolicyviolation` + pesan konsol "Content Security Policy") dan galat
JavaScript (`pageerror`). Data, akun, dan sandi FIKTIF; server = StaticLiveServerTestCase lokal.
"""

import os
import unittest

from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings
from django.urls import reverse

from apps.core.tests.test_pemeliharaan import ADMIN, HIDUP, MATI
from apps.kredensial import pemilik
from apps.kredensial.models import Kredensial
from django.contrib.auth.models import Permission
from apps.monitoring.tests.base import SANDI_UJI, DataMonitoring, akun

PANTAU_CSP = """
window.__csp = [];
document.addEventListener("securitypolicyviolation", e => window.__csp.push(e.violatedDirective + " " + e.blockedURI));
"""
TOKEN = "T" * 43


@unittest.skipUnless(os.environ.get("PLKK_UJI_BROWSER") == "1", "opt-in: Playwright/Chromium")
class CspBrowserTest(DataMonitoring, StaticLiveServerTestCase):
    def setUp(self):
        self.siapkan_data()
        self.k = Kredensial.objects.create(faskes=self.rs_1, periode=2027, pemilik_browser=pemilik.hash_token(TOKEN))
        self.admin = akun(ADMIN)
        for kode in ("kelola_draft", "ekspor_nasional"):
            self.admin.user_permissions.add(Permission.objects.get(content_type__app_label="monitoring", codename=kode))
        from playwright.sync_api import sync_playwright

        pw = self.enterContext(sync_playwright())
        browser = pw.chromium.launch(headless=True)
        self.addCleanup(browser.close)
        self.konteks = browser.new_context()
        self.konteks.add_init_script(PANTAU_CSP)
        self.page = self.konteks.new_page()
        self.page.set_default_timeout(20000)
        self.galat, self.konsol = [], []
        self.page.on("pageerror", lambda e: self.galat.append(str(e)))
        self.page.on("console", lambda m: self.konsol.append(m.text) if "Content Security Policy" in m.text else None)

    def buka(self, path):
        r = self.page.goto(self.live_server_url + path)
        self.page.wait_for_load_state("networkidle")
        return r

    def bersih(self, label):
        csp = self.page.evaluate("window.__csp")
        self.assertEqual((csp, self.konsol, self.galat), ([], [], []), label)

    @override_settings(**MATI, MONITORING_EKSPOR_AKTIF=True, FASKES_BARU_AKTIF=True, FORMULIR_PRATAMA_AKTIF=True)
    def test_halaman_aplikasi_tanpa_pelanggaran_csp(self):
        self.konteks.add_cookies([{"name": pemilik.NAMA_COOKIE, "value": TOKEN, "url": self.live_server_url}])
        for path in ("/", "/kredensial/baru/", f"/kredensial/{self.k.pk}/", f"/kredensial/{self.k.pk}/identitas/",
                     f"/kredensial/{self.k.pk}/legalitas/", f"/kredensial/{self.k.pk}/sdm/", f"/kredensial/{self.k.pk}/sarana-prasarana/",
                     f"/kredensial/{self.k.pk}/aspek-lainnya/", f"/kredensial/{self.k.pk}/review/", "/plkb/baru/"):
            r = self.buka(path)
            self.assertEqual(r.status, 200, path)
            self.assertIn("script-src 'self'", r.headers["content-security-policy"])
            self.bersih(path)
        # Pemilih faskes (fetch API JSON di bawah CSP connect-src 'self') tetap bekerja.
        self.buka("/kredensial/baru/")
        self.page.select_option("select[name=wilayah]", str(self.w_a.pk))
        self.page.wait_for_function("document.querySelectorAll('select[name=kantor] option').length > 1")
        self.bersih("pemilih faskes")

    @override_settings(**HIDUP, MONITORING_EKSPOR_AKTIF=True)
    def test_alur_admin_pemeliharaan_dan_monitoring(self):
        r = self.buka(reverse("pemeliharaan:masuk"))
        self.assertEqual(r.status, 200)
        self.page.locator("#id_username").fill(ADMIN)
        self.page.locator("#id_password").fill(SANDI_UJI)
        self.page.locator("button[type=submit]").click()
        self.page.wait_for_url(self.live_server_url + "/")
        self.bersih("masuk pemeliharaan")
        for path in ("/", "/kredensial/baru/", reverse("monitoring:dashboard"), reverse("monitoring:ekspor_semua"),
                     reverse("monitoring:ekspor"), reverse("monitoring:kanwil", args=[self.w_a.pk])):
            r = self.buka(path)
            self.assertEqual(r.status, 200, path)
            self.bersih(path)
        self.buka(reverse("monitoring:ekspor_semua"))
        self.assertTrue(self.page.evaluate("typeof window.fflate === 'object'"))  # pustaka ZIP termuat di bawah CSP
        self.assertGreater(self.page.locator("#ekspor-kanwil tbody tr").count(), 0)  # tombol ZIP per Kanwil dirender JS/HTML

    @override_settings(**HIDUP)
    def test_halaman_503_script_pulih_berjalan_dari_berkas_statis(self):
        self.buka(reverse("pemeliharaan:halaman"))
        path = f"/kredensial/{self.k.pk}/identitas/"
        self.page.evaluate("p => sessionStorage.setItem('plkk_isian:' + p, JSON.stringify({isian: {}}))", path)
        r = self.buka(path)
        self.assertEqual(r.status, 503)
        self.assertTrue(self.page.locator("#info-pulih").is_visible())
        self.assertTrue(self.page.evaluate("p => JSON.parse(sessionStorage.getItem('plkk_isian:' + p)).pulih", path))
        self.bersih("503 pulih")
