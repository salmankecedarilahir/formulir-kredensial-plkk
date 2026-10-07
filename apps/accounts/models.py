from django.contrib.auth.models import AbstractUser


class User(AbstractUser):
    """User aplikasi.

    Dibuat sebagai custom user model sejak awal (rekomendasi Django) agar role
    Rumah Sakit / BPJS dapat ditambahkan nanti tanpa migrasi user model yang
    rumit. Pada MVP hanya admin (is_staff=True) yang dapat menggunakan aplikasi.
    """

    class Meta(AbstractUser.Meta):
        verbose_name = "user"
        verbose_name_plural = "user"
