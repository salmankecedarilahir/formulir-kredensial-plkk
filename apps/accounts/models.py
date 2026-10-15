from django.contrib.auth.models import AbstractUser


class User(AbstractUser):
    """User aplikasi.

    Dibuat sebagai custom user model sejak awal (rekomendasi Django) agar role
    Rumah Sakit / BPJS dapat ditambahkan nanti tanpa migrasi user model yang
    rumit. Aplikasi demo tidak memakai login; User dipakai Django admin internal dan aktor audit sistem
    (apps/accounts/aktor.py).
    """

    class Meta(AbstractUser.Meta):
        verbose_name = "user"
        verbose_name_plural = "user"
