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

    def ready(self):
        """Muat library tesserocr SAAT START (thread utama).

        `import tesserocr` memanggil signal.signal(), yang hanya boleh dari thread utama. Runtime Vercel menangani
        request di thread lain, sehingga impor pertama di dalam request gagal ("signal only works in main thread").
        Kegagalan di sini tidak menghentikan aplikasi: engine melaporkannya sebagai OCR tidak tersedia.
        """
        from django.conf import settings

        if getattr(settings, "OCR_DINONAKTIFKAN", False) or getattr(settings, "OCR_ENGINE", "") != "tesserocr":
            return
        from .engines import muat_tesserocr

        muat_tesserocr()
