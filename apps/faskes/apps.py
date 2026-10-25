from django.apps import AppConfig


class FaskesConfig(AppConfig):
    """Master wilayah dan master fasilitas kesehatan (faskes), termasuk ETL import Excel."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.faskes"
    verbose_name = "Master Faskes"

    def ready(self):
        from . import checks  # noqa: F401  (mendaftarkan system check)
