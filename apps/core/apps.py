from django.apps import AppConfig


class CoreConfig(AppConfig):
    """Komponen bersama lintas app (abstract model, utilitas umum)."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.core"

    def ready(self):
        from . import checks  # noqa: F401 - mendaftarkan system check keamanan deployment
