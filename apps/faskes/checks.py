"""System check konfigurasi klasifikasi faskes (dijalankan `manage.py check` dan saat server mulai)."""

from django.conf import settings
from django.core.checks import Warning, register


@register()
def cek_pengelolaan_klasifikasi(app_configs, **kwargs):
    """Saklar pengelolaan hidup tanpa login wajib tidak membuka apa pun (gagal tertutup), tetapi patut diperingatkan."""
    if getattr(settings, "KLASIFIKASI_FASKES_PENGELOLAAN_AKTIF", False) and not settings.AUTH_WAJIB:
        return [
            Warning(
                "KLASIFIKASI_FASKES_PENGELOLAAN_AKTIF hidup tetapi AUTH_WAJIB=False: pengelolaan klasifikasi tetap DITOLAK "
                "(404) karena tidak ada autentikasi.",
                hint="Aktifkan login (AUTH_WAJIB=True + Google OAuth) lebih dulu, atau matikan saklar pengelolaan.",
                id="faskes.W001",
            )
        ]
    return []
