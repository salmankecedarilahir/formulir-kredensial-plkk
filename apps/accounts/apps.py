from django.apps import AppConfig


class AccountsConfig(AppConfig):
    """User, login/logout, dan pembatasan akses admin."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.accounts"
