from django.apps import AppConfig


class KredensialConfig(AppConfig):
    """Proses kredensial per faskes per periode: dashboard, pembuatan, dan (nanti) pengisian formulir."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.kredensial"
    verbose_name = "Kredensial"
