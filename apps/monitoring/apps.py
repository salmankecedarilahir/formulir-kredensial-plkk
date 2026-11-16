from django.apps import AppConfig


class MonitoringConfig(AppConfig):
    """Dashboard monitoring nasional (read-only) untuk administrator, di URL tersembunyi dengan login dan izin tersendiri."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.monitoring"
    verbose_name = "Monitoring nasional"
