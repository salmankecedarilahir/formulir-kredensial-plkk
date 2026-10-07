from django.apps import AppConfig


class OcrConfig(AppConfig):
    """OCR dokumen (belum diimplementasikan).

    Rencana: hasil OCR mentah disimpan apa adanya dan tidak pernah ditimpa;
    koreksi admin dan data final hasil verifikasi disimpan terpisah, dengan
    audit trail setiap perubahan. Lihat docs/ARSITEKTUR.md.
    """

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.ocr"
    verbose_name = "OCR"
