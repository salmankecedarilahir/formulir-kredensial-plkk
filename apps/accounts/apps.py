from django.apps import AppConfig


class AccountsConfig(AppConfig):
    """User internal (Django admin + aktor audit sistem). Tanpa login/logout aplikasi."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.accounts"
