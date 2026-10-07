from django.apps import AppConfig


class DocumentsConfig(AppConfig):
    """Pengelolaan file dokumen kredensial.

    Tahap 3: dokumen Aspek Legalitas (Izin Operasional, SIP) — upload tervalidasi ke
    storage privat, hasil ekstraksi mentah, koreksi & konfirmasi admin; serta system
    check template PDF resmi. Tahap berikutnya: daftar dokter, PDF hasil export
    (storage/generated_pdf/) dan PDF bertanda tangan (storage/signed_pdf/) yang
    disimpan terpisah. Template PDF resmi hanya pernah DIBACA, tidak pernah ditulis.
    """

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.documents"

    def ready(self):
        from . import checks  # noqa: F401  (mendaftarkan system check)
