from django.apps import AppConfig


class DocumentsConfig(AppConfig):
    """Pengelolaan file dokumen kredensial.

    Tahap ini: memastikan template PDF resmi dikenali project (system check).
    Tahap berikutnya: upload dokumen legalitas & daftar dokter, PDF hasil export
    (storage/generated_pdf/) dan PDF bertanda tangan (storage/signed_pdf/) yang
    disimpan terpisah. Template PDF resmi hanya pernah DIBACA, tidak pernah ditulis.
    """

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.documents"

    def ready(self):
        from . import checks  # noqa: F401  (mendaftarkan system check)
