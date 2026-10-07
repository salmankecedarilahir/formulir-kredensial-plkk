from django.apps import AppConfig


class OcrConfig(AppConfig):
    """Engine ekstraksi teks LOKAL (tanpa model/database).

    Berisi adapter engine (`engines.py`: text layer PDF via pypdf, OCR via
    program Tesseract lokal, render PDF scan via pypdfium2), pipeline
    file -> teks (`pipeline.py`), dan parser field (`parsers.py`). Tidak ada
    layanan cloud/API pihak ketiga. Penyimpanan hasil mentah dan data
    terverifikasi ada di app `documents`. Lihat docs/ARSITEKTUR.md bagian 13.
    """

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.ocr"
    verbose_name = "OCR"
