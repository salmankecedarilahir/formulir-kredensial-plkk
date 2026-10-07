import hashlib
from pathlib import Path

from django.conf import settings
from django.core.checks import Error, Tags, Warning, register


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


@register(Tags.files)
def check_template_pdf_resmi(app_configs, **kwargs):
    """Pastikan template PDF resmi tersedia, berupa PDF, dan (jika hash dipasang) tidak berubah.

    Pemeriksaan sengaja ringan (tanpa parsing PDF) karena dijalankan setiap
    perintah manage.py; validasi isi PDF dilakukan oleh test.
    """
    path = Path(settings.OFFICIAL_PDF_TEMPLATE_PATH)
    if not path.is_file():
        return [
            Warning(
                "Template PDF resmi belum tersedia.",
                hint=f"Letakkan file resmi (tanpa diubah) di: {path}",
                id="documents.W001",
            )
        ]

    with open(path, "rb") as f:
        header = f.read(5)
    if header != b"%PDF-":
        return [
            Error(
                "Template PDF resmi kosong atau bukan file PDF.",
                hint=f"Periksa file: {path}",
                id="documents.E002",
            )
        ]

    expected = settings.OFFICIAL_PDF_TEMPLATE_SHA256.strip().lower()
    if expected and sha256_file(path) != expected:
        return [
            Error(
                "Template PDF resmi berbeda dari versi yang tercatat (SHA-256 tidak cocok).",
                hint="File template resmi tidak boleh diubah. Kembalikan file asli.",
                id="documents.E001",
            )
        ]
    return []
