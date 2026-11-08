"""Regresi tampilan responsif: hanya presentasi (viewport, CSS, atribut data-label tabel kartu)."""

from html.parser import HTMLParser
from pathlib import Path

from django.test import TestCase
from django.urls import reverse

from apps.kredensial.tests.base import DataUjiMixin

CSS = Path(__file__).resolve().parents[3] / "static" / "css" / "app.css"


class _TabelStack(HTMLParser):
    """Kumpulkan sel <td> pada tabel `table--stack` beserta atribut/isi-nya."""

    def __init__(self):
        super().__init__()
        self.dalam_stack = 0
        self.dalam_tabel = []
        self.sel = []  # (atribut, ada_isi)
        self._td = None

    def handle_starttag(self, tag, attrs):
        atribut = dict(attrs)
        if tag == "table":
            stack = "table--stack" in (atribut.get("class") or "").split()
            self.dalam_tabel.append(stack)
            self.dalam_stack += stack
        elif tag == "td" and self.dalam_tabel and self.dalam_tabel[-1]:
            self._td = [atribut, False]
            self.sel.append(self._td)
        elif self._td is not None:
            self._td[1] = True

    def handle_data(self, data):
        if self._td is not None and data.strip():
            self._td[1] = True

    def handle_endtag(self, tag):
        if tag == "td":
            self._td = None
        elif tag == "table" and self.dalam_tabel:
            self.dalam_stack -= self.dalam_tabel.pop()


def sel_stack(html):
    parser = _TabelStack()
    parser.feed(html)
    return parser.sel


class ViewportDanCssTests(TestCase):
    def test_meta_viewport_tanpa_blokir_zoom(self):
        html = self.client.get(reverse("kredensial:dashboard")).content.decode()
        self.assertIn('name="viewport"', html)
        self.assertIn("width=device-width, initial-scale=1", html)
        for terlarang in ("user-scalable", "maximum-scale"):
            self.assertNotIn(terlarang, html)

    def test_css_memiliki_breakpoint_responsif(self):
        css = CSS.read_text(encoding="utf-8")
        for fragmen in ("@media (max-width: 860px)", "@media (max-width: 700px)", "@media (max-width: 400px)", "(pointer: coarse)", ".table--stack"):
            with self.subTest(fragmen=fragmen):
                self.assertIn(fragmen, css)
        self.assertNotIn("user-scalable", css)


class TabelKartuTests(DataUjiMixin, TestCase):
    """Setiap sel tabel yang berubah menjadi kartu di HP harus punya label (tidak ada kolom yang kehilangan judul)."""

    def setUp(self):
        self.kredensial = self.buat_kredensial()

    def assertSemuaSelBerlabel(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        sel = sel_stack(response.content.decode())
        self.assertTrue(sel, f"{url}: tidak ada tabel table--stack")
        for atribut, ada_isi in sel:
            if not ada_isi:
                continue  # sel kosong disembunyikan CSS
            kelas = (atribut.get("class") or "").split()
            with self.subTest(url=url, sel=atribut):
                self.assertTrue(
                    atribut.get("data-label") or {"stack-aksi", "stack-kosong", "stack-penuh"} & set(kelas),
                    f"{url}: <td> tanpa data-label",
                )

    def test_dashboard(self):
        self.assertSemuaSelBerlabel(reverse("kredensial:dashboard"))

    def test_sarpras(self):
        self.assertSemuaSelBerlabel(reverse("sarpras:sarpras", args=[self.kredensial.pk]))

    def test_aspek_lainnya(self):
        self.assertSemuaSelBerlabel(reverse("aspek_lainnya:aspek_lainnya", args=[self.kredensial.pk]))

    def test_sdm_baru_hanya_tabel_rekap_berlabel(self):
        # SDM baru berupa kartu Ya/Tidak + input jumlah; satu-satunya tabel = Rekap SIP Dokter (kartu di layar sempit).
        html = self.client.get(reverse("sdm:sdm", args=[self.kredensial.pk])).content.decode()
        self.assertEqual(html.count("<table"), 1)
        self.assertIn("table--rekap table--stack", html)
        self.assertSemuaSelBerlabel(reverse("sdm:sdm", args=[self.kredensial.pk]))

    def test_sdm_lama(self):
        from apps.sdm.models import KandidatDokter

        KandidatDokter.objects.create(kredensial=self.kredensial, sumber="MANUAL", nama="dr. Fiktif Lama", kategori="DOKTER_UMUM")
        self.assertSemuaSelBerlabel(reverse("sdm:sdm", args=[self.kredensial.pk]))

    def test_ringkasan_legalitas(self):
        self.assertSemuaSelBerlabel(reverse("kredensial:detail", args=[self.kredensial.pk]))

    def test_review(self):
        self.assertSemuaSelBerlabel(reverse("kredensial:review", args=[self.kredensial.pk]))


class LogoNavbarTests(TestCase):
    def test_logo_bpjs_di_brand_navbar(self):
        html = self.client.get(reverse("kredensial:dashboard")).content.decode()
        self.assertIn("/static/images/bpjs-ketenagakerjaan-logo.webp", html)
        self.assertIn('alt="BPJS Ketenagakerjaan"', html)
        self.assertEqual(html.count('class="brand"'), 1)  # logo + nama dalam satu link, tanpa link ganda
        self.assertTrue((CSS.parents[1] / "images" / "bpjs-ketenagakerjaan-logo.webp").is_file())

    def test_logo_memiliki_latar_putih_agar_terbaca(self):
        css = CSS.read_text(encoding="utf-8")
        blok = css[css.index(".brand__logo {"):].split("}")[0]
        self.assertIn("background: #fff", blok)
        self.assertIn("width: auto", blok)  # rasio asli terjaga
