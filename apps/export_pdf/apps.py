from django.apps import AppConfig


class ExportPdfConfig(AppConfig):
    """Dokumen akhir (Tahap 8): export PDF resmi (overlay di atas template resmi), snapshot nilai final
    per versi export, upload PDF bertanda tangan (offline), arsip/riwayat.

    Template resmi hanya DIBACA; setiap export menghasilkan file baru. Koordinat overlay terpusat di
    mapping.py, data yang ditulis berasal dari snapshot (snapshot.py), rendering di overlay.py.
    """

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.export_pdf"
    verbose_name = "Dokumen akhir (export PDF resmi)"
