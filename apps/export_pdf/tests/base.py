"""Fixture SINTETIS untuk test dokumen akhir (Tahap 8).

Memakai alur pengisian Tahap 2-7 yang sudah ada (ReviewTestBase): nama faskes/dokter fiktif, dokumen
sintetis, storage di folder temporary (MEDIA_ROOT di-override, dihapus setelah test), ekstraktor palsu,
HARI_INI tetap. PDF hasil export dan "scan bertanda tangan" dibuat di memori/folder temporary; tidak ada
PDF yang di-commit.
"""

import hashlib
import io
import os
from pathlib import Path

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from apps.documents.tests.fixtures import gambar
from apps.export_pdf import services
from apps.export_pdf.models import SUBFOLDER_GENERATED, SUBFOLDER_SIGNED, ExportPDF
from apps.kredensial.tests.test_review import ReviewTestBase
from apps.sdm import services as sdm_services
from apps.sdm.tests.base import daftar_dokter_umum, jawaban_manual

TEMPLATE = Path(settings.OFFICIAL_PDF_TEMPLATE_PATH)
TEMPLATE_ADA = TEMPLATE.is_file()
SHA256_TEMPLATE_RESMI = "483cf49d24a07b11c86e3c1087614663716a46f0d01f1e44be61f360fcdabe88"

# Data lengkap standar ReviewTestBase.lengkapi(): a = 17, b = 57, c = 8 -> 68 + 171 + 16 = 255 -> 79,94% -> A.
TOTAL_STANDAR = 255
PERSENTASE_STANDAR = "79,94%"


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_path(path):
    return sha256_bytes(Path(path).read_bytes())


def pdf_kosong(jumlah_halaman=4, *, password=None, ukuran=(595, 842)):
    """PDF valid sintetis (mewakili hasil scan) dengan `jumlah_halaman` halaman kosong."""
    from pypdf import PdfWriter

    writer = PdfWriter()
    for _ in range(jumlah_halaman):
        writer.add_blank_page(width=ukuran[0], height=ukuran[1])
    if password:
        writer.encrypt(user_password=password, owner_password=password, algorithm="RC4-128")
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def gambar_png():
    return gambar("PNG")


def unggah_pdf_ttd(nama="formulir-ttd.pdf", isi=None, jumlah_halaman=4):
    return SimpleUploadedFile(nama, isi if isi is not None else pdf_kosong(jumlah_halaman), content_type="application/pdf")


def teks_area(pdf, halaman, kotak):
    """Teks PDF (bytes atau path) di dalam kotak (x0, y0, x1, y1) halaman `halaman` (1-based)."""
    import pypdfium2 as pdfium

    dokumen = pdfium.PdfDocument(pdf)
    try:
        page = dokumen[halaman - 1]
        x0, y0, x1, y1 = kotak
        return page.get_textpage().get_text_bounded(left=x0, bottom=y0, right=x1, top=y1)
    finally:
        dokumen.close()


def teks_halaman(pdf, halaman):
    import pypdfium2 as pdfium

    dokumen = pdfium.PdfDocument(pdf)
    try:
        return dokumen[halaman - 1].get_textpage().get_text_range()
    finally:
        dokumen.close()


def render_area(pdf, halaman, kotak, skala=2):
    """Piksel (bytes RGB) kotak (x0, y0, x1, y1) pt pada halaman `halaman` dirender pypdfium2."""
    import pypdfium2 as pdfium

    dokumen = pdfium.PdfDocument(pdf)
    try:
        page = dokumen[halaman - 1]
        tinggi = page.get_height()
        gambar = page.render(scale=skala).to_pil().convert("RGB")
        x0, y0, x1, y1 = kotak
        potong = gambar.crop((int(x0 * skala), int((tinggi - y1) * skala), int(x1 * skala), int((tinggi - y0) * skala)))
        return potong.tobytes()
    finally:
        dokumen.close()


class ExportTestBase(ReviewTestBase):
    """ReviewTestBase (Tahap 7) + helper export. Login admin sudah dilakukan di setUp."""

    def setUp(self):
        super().setUp()
        self.url_generate = reverse("export_pdf:generate", args=[self.kredensial.pk])

    # --- aksi ------------------------------------------------------------------------------------
    def generate(self, data=None, kredensial=None, **kwargs):
        url = reverse("export_pdf:generate", args=[(kredensial or self.kredensial).pk])
        return self.client.post(url, data or {}, **kwargs)

    def export(self, kredensial=None):
        return services.buat_export(self.segar(kredensial), oleh=self.admin)

    def upload_ttd(self, versi=1, berkas=None, kredensial=None, data=None):
        url = reverse("export_pdf:upload_ttd", args=[(kredensial or self.kredensial).pk, versi])
        return self.client.post(url, {"berkas": berkas or unggah_pdf_ttd(), **(data or {})})

    def sdm_dokter_umum_tanpa_aturan(self, jumlah):
        """Semua bagian lengkap kecuali SDM dengan jumlah dokter umum 0/6 (PERLU KONFIRMASI, aturan Tahap 4)."""
        self.isi_identitas()
        self.isi_legalitas()
        self.finalkan(daftar_dokter_umum(jumlah))
        sdm_services.simpan_aspek_sdm(self.segar(), jawaban_manual(), oleh=self.admin, lengkap=False)
        self.isi_sarpras()
        self.isi_lainnya()

    # --- pembacaan -------------------------------------------------------------------------------
    def jumlah_export(self, kredensial=None):
        return ExportPDF.objects.filter(kredensial=kredensial or self.kredensial).count()

    def file_di(self, subfolder):
        folder = Path(self.media_root) / subfolder
        return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []

    def file_generated(self):
        return self.file_di(SUBFOLDER_GENERATED)

    def file_signed(self):
        return self.file_di(SUBFOLDER_SIGNED)

    def path_file(self, field):
        return Path(self.media_root) / field.name

    def assertDiStoragePrivat(self, field, subfolder):
        nama = field.name
        self.assertRegex(nama, rf"^{subfolder}/[0-9a-f]{{32}}\.pdf$")
        path = self.path_file(field)
        self.assertTrue(path.is_file())
        self.assertEqual(os.path.commonpath([path.resolve(), Path(self.media_root).resolve()]), str(Path(self.media_root).resolve()))
        with self.assertRaises(NotImplementedError):
            field.storage.url(nama)  # tidak ada URL publik
