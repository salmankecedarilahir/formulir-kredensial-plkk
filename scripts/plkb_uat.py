"""Browser UAT on a fresh LOCAL synthetic SQLite scratch only. Never reads .env or uses a remote host.

Optional developer dependency: playwright (not required by the application).
Usage: python scripts/plkb_uat.py --output <existing-local-directory>
Creates a unique scratch subdirectory containing screenshots, PDF, database and report; stops its server on exit.
"""
import argparse
import asyncio
import io
import json
import os
from pathlib import Path
import tempfile
import threading
from urllib.parse import urlsplit
from wsgiref.simple_server import WSGIRequestHandler, make_server


def setup(output):
    if os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV"):
        raise RuntimeError("UAT hanya dapat dijalankan di komputer lokal.")
    if not output.is_dir():
        raise RuntimeError("--output harus direktori lokal yang sudah ada.")
    directory = Path(tempfile.mkdtemp(prefix="plkb-uat-", dir=output))
    keep = {"SYSTEMROOT", "WINDIR", "COMSPEC", "SYSTEMDRIVE", "TEMP", "TMP", "PATH", "USERPROFILE",
            "APPDATA", "LOCALAPPDATA", "HOMEDRIVE", "HOMEPATH", "HOME", "PLAYWRIGHT_BROWSERS_PATH"}
    for key in list(os.environ):
        if key.upper() not in keep:
            del os.environ[key]
    os.environ.update(PYTHON_DOTENV_DISABLED="1", DJANGO_SETTINGS_MODULE="config.settings", AUTH_WAJIB="False",
                      DATABASE_URL="", DB_ENGINE="sqlite", DB_NAME=str(directory / "scratch.sqlite3"),
                      PLKB_AKTIF="True", KREDENSIAL_PER_BROWSER_AKTIF="True", FASKES_BARU_AKTIF="True",
                      KLASIFIKASI_FASKES_AKTIF="True", FORMULIR_PRATAMA_AKTIF="True", ROUTING_NAMA_FASKES_AKTIF="True")
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import django
    django.setup()
    from django.conf import settings
    assert settings.DATABASES["default"]["ENGINE"] == "django.db.backends.sqlite3"
    assert Path(settings.DATABASES["default"]["NAME"]).parent == directory
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
    settings.MEDIA_ROOT = directory / "storage"
    from django.core.management import call_command
    call_command("migrate", interactive=False, verbosity=0)
    from apps.faskes.models import Faskes, KantorCabang, NAMA_WILAYAH_DEMO, Wilayah
    w = Wilayah.objects.create(nama="KANWIL SINTETIS A")
    other = Wilayah.objects.create(nama="KANWIL SINTETIS B")
    Wilayah.objects.create(nama=NAMA_WILAYAH_DEMO)
    office = KantorCabang.objects.create(wilayah=w, nama="KANTOR SINTETIS A")
    other_office = KantorCabang.objects.create(wilayah=other, nama="KANTOR SINTETIS B")
    Faskes.objects.create(wilayah=w, kantor=office, kode_faskes="SINT-RS", nama_faskes="RS SINTETIS")
    Faskes.objects.create(wilayah=w, kantor=office, kode_faskes="SINT-KLINIK", nama_faskes="KLINIK SINTETIS")
    return directory, w.pk, other.pk, office.pk, other_office.pk


async def uat(directory, base, w, other, office, other_office):
    from playwright.async_api import async_playwright, expect
    from pypdf import PdfReader
    from apps.plkb import katalog

    failures, checks, unexpected_requests = [], [], []
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 1000})
        page = await context.new_page()
        page.on("pageerror", lambda error: failures.append(str(error)))
        page.on("request", lambda request: unexpected_requests.append({"url": request.url, "type": request.resource_type})
                if urlsplit(request.url).path.endswith("/null") else None)

        async def local_only(route):
            if urlsplit(route.request.url).hostname == "127.0.0.1":
                await route.continue_()
            else:
                failures.append("External browser request blocked: " + route.request.url)
                await route.abort()

        await context.route("**/*", local_only)
        await page.goto(base)
        links = await page.locator("nav[aria-label='Navigasi utama'] a").all_text_contents()
        assert links[:3] == ["Dashboard", "Buat Kredensial Baru", "Formulir PLKB"]
        await page.get_by_role("link", name="Formulir PLKB", exact=True).click()
        assert await page.locator("select[name='faskes'], input[name='kode_faskes'], [name='jenis_formulir']").count() == 0
        assert "DEMO" not in " ".join(await page.locator("#id_wilayah option").all_text_contents())
        await page.screenshot(path=str(directory / "01-buat-desktop.png"), full_page=True)
        for width in (320, 390, 768, 1440):
            await page.set_viewport_size({"width": width, "height": 1000})
            assert await page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), f"Create overflow at {width}px"
        await page.select_option("#id_wilayah", str(w))
        await expect(page.locator("#id_kantor option")).to_have_count(2)
        await page.select_option("#id_kantor", str(office))
        await page.select_option("#id_wilayah", str(other))
        await expect(page.locator("#id_kantor option")).to_have_count(2)
        await expect(page.locator("#id_kantor")).to_have_value("")
        assert await page.locator("#id_kantor option").last.get_attribute("value") == str(other_office)
        # Delayed A must not replace B after the user changes Kanwil a second time.
        await page.evaluate("""(region) => {
          window.__plkbOriginalFetch = window.fetch;
          window.__plkbSlowDone = false;
          window.fetch = (url, options) => {
            if (String(url).includes('/plkb/api/kantor/') && String(url).includes('wilayah=' + region)) {
              return window.__plkbOriginalFetch(url, {...options, signal: undefined}).then(response =>
                new Promise(resolve => setTimeout(() => { window.__plkbSlowDone = true; resolve(response); }, 200)));
            }
            return window.__plkbOriginalFetch(url, options);
          };
        }""", str(w))
        await page.select_option("#id_wilayah", str(w))
        await page.select_option("#id_wilayah", str(other))
        await page.wait_for_function("window.__plkbSlowDone === true")
        await expect(page.locator("#id_kantor option").last).to_have_attribute("value", str(other_office))
        await page.evaluate("() => { window.fetch = window.__plkbOriginalFetch; }")
        # A failed fetch exposes a GET-only fallback; it cannot silently submit an old office.
        async def fail_office(route):
            await route.fulfill(status=503, content_type="application/json", body='{"error":"synthetic"}')

        await page.route("**/plkb/api/kantor/**", fail_office)
        await page.select_option("#id_wilayah", str(w))
        await expect(page.locator("#muat-kantor-plkb")).to_be_visible()
        await expect(page.locator("#buat-plkb")).to_be_disabled()
        await page.unroute("**/plkb/api/kantor/**", fail_office)
        await page.locator("#muat-kantor-plkb").click()
        await expect(page.locator("#id_kantor option")).to_have_count(2)
        await page.select_option("#id_wilayah", str(other))
        await expect(page.locator("#id_kantor option").last).to_have_attribute("value", str(other_office))
        await page.select_option("#id_wilayah", str(w))
        await expect(page.locator("#id_kantor option")).to_have_count(2)
        await page.select_option("#id_kantor", str(office))
        await page.fill("#id_nama", "PLKB Pelatihan Mandiri Sintetis")
        await page.fill("#id_periode", "2026")
        await page.get_by_role("button", name="Buat Draft Kredensial PLKB", exact=True).click()
        await page.wait_for_url("**/plkb/*/formulir/")
        form_url = page.url
        detail_url = form_url.removesuffix("formulir/")
        result_url = detail_url + "hasil/"
        pdf_url = detail_url + "pdf/"
        await page.locator("input[name='B35'][value='C36']").check()
        await page.fill("#id_alamat", "Jalan Pelatihan Sintetis No. 1")
        await page.get_by_role("button", name="Simpan draft", exact=True).click()
        await page.wait_for_url(result_url)
        await expect(page.get_by_text("Nilai akhir belum tersedia.", exact=False)).to_be_visible()
        await page.get_by_role("link", name="Buka / lanjutkan pengisian").click()
        await expect(page.locator("input[name='B35'][value='C36']")).to_be_checked()
        await expect(page.locator("#id_alamat")).to_have_value("Jalan Pelatihan Sintetis No. 1")
        identities = dict(alamat="Jalan Pelatihan Sintetis No. 1", kode_pos="12345", nomor_telepon="0215550101",
                          email="plkb@example.test", npwp="12.345.678.9-012.000", nama_pemilik="Pimpinan Sintetis",
                          telepon_pemilik="081234567890", email_pemilik="pimpinan@example.test", kota_penilaian="Kota Sintetis",
                          tanggal_penilaian="2026-10-28", tim_penilai="Tim Penilai Sintetis", jabatan_tim="Penilai",
                          kepala_kantor="Kepala Kantor Sintetis")
        for key, value in identities.items():
            await page.fill(f"#id_{key}", value)
        await page.select_option("#id_status_kepemilikan", "Swasta")
        for item in katalog.LEGALITAS:
            await page.locator(f"input[name='{item['kode']}'][value='ya']").check()
        for item in katalog.ITEM_SKOR:
            option = max(item["pilihan"], key=lambda p: p["skor"])
            await page.locator(f"input[name='{item['kode']}'][value='{option['kode']}']").check()
        body = await page.locator("main").inner_text()
        assert "Bobot" not in body and "Nilai Akhir" not in body
        await page.screenshot(path=str(directory / "02-formulir-desktop.png"), full_page=True)
        for width in (320, 390, 768, 1440):
            await page.set_viewport_size({"width": width, "height": 1000})
            assert await page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), f"Form overflow at {width}px"
        await page.set_viewport_size({"width": 390, "height": 844})
        await page.evaluate("window.scrollTo(0, 0)")
        await page.screenshot(path=str(directory / "06-formulir-mobile-viewport.png"))
        await page.screenshot(path=str(directory / "03-formulir-mobile.png"), full_page=True)
        await page.get_by_role("button", name="Simpan isian lengkap", exact=False).click()
        await page.wait_for_url(result_url)
        await expect(page.get_by_text("Total 242 / 242", exact=False)).to_be_visible()
        await expect(page.get_by_text("Kategori A", exact=False)).to_be_visible()
        await page.screenshot(path=str(directory / "04-hasil-mobile.png"), full_page=True)
        await page.screenshot(path=str(directory / "07-hasil-mobile-viewport.png"))
        for width in (320, 390, 768, 1440):
            await page.set_viewport_size({"width": width, "height": 1000})
            assert await page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), f"Overflow at {width}px"
        await page.screenshot(path=str(directory / "05-hasil-desktop.png"), full_page=True)
        await page.screenshot(path=str(directory / "08-hasil-desktop-viewport.png"))
        pdf = await context.request.get(pdf_url)
        assert pdf.status == 200
        pdf_content = await pdf.body()
        (directory / "plkb-sintetis.pdf").write_bytes(pdf_content)
        reader = PdfReader(io.BytesIO(pdf_content))
        text = "\n".join(p.extract_text() for p in reader.pages)
        assert "100,00%" in text and "Kategori Kredensial: A" in text and "PLKB Pelatihan Mandiri Sintetis" in text
        assert "Kepala Kantor Sintetis" in text and "Tim Penilai Sintetis" in text
        checks += ["create-manual-no-master", "kanwil-no-demo-office-reset", "draft-save-reopen", "complete-242-category-A",
                   "no-score-on-input", "HTML-PDF-parity", "responsive-all-pages-320-390-768-1440",
                   "stale-office-fetch-ignored", "office-error-GET-fallback"]

        stranger = await browser.new_context()
        for url in (detail_url, form_url, result_url, pdf_url):
            assert (await stranger.request.get(url)).status == 404
        await page.goto(base)
        await expect(page.get_by_role("link", name="PLKB Pelatihan Mandiri Sintetis", exact=True)).to_be_visible()
        await page.get_by_role("link", name="Buat Kredensial Baru", exact=True).first.click()
        await expect(page.locator("#tombol-faskes-baru")).to_be_visible()
        routing = await context.request.get(base + f"/faskes/api/faskes/?wilayah={w}")
        assert {r["formulir"] for r in (await routing.json())["results"]} == {"RS", "PRATAMA"}
        checks += ["cross-browser-detail-form-result-pdf-404", "dashboard-ownership", "existing-RS-Pratama-routing-FaskesBaru"]

        from django.conf import settings
        settings.PLKB_AKTIF = False
        for url in (base + "/plkb/baru/", form_url):
            assert (await context.request.get(url)).status == 404
        assert (await context.request.get(result_url)).status == 200
        assert (await context.request.get(pdf_url)).status == 200
        assert (await stranger.request.get(result_url)).status == 404
        assert "Formulir PLKB" not in await (await context.request.get(base)).text()
        checks.append("flag-off-preserves-owned-history")
        await stranger.close()
        await context.close()
        await browser.close()
    assert not failures, failures
    assert not unexpected_requests, unexpected_requests
    return dict(status="PASS", checks=checks, browser_errors=failures, pdf_pages=len(reader.pages), directory=str(directory))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    directory, w, other, office, other_office = setup(args.output)
    from django.contrib.staticfiles.handlers import StaticFilesHandler
    from django.core.wsgi import get_wsgi_application

    class QuietHandler(WSGIRequestHandler):
        def log_message(self, *args):
            pass

    server = make_server("127.0.0.1", 0, StaticFilesHandler(get_wsgi_application()), handler_class=QuietHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        result = asyncio.run(uat(directory, f"http://127.0.0.1:{server.server_port}", w, other, office, other_office))
        (directory / "report.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps(result, indent=2))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=10)


if __name__ == "__main__":
    main()
