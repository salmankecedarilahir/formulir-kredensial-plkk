"""Context processor: tandai halaman aplikasi yang dilayani kepada akun allowlist selama mode pemeliharaan."""

from django.conf import settings


def pemeliharaan_admin(request):
    """True hanya bila request ini lolos pemeliharaan sebagai akun allowlist (diset middleware); selain itu False.

    Untuk sesi administrator juga memberi jeda ping (detik) bagi static/js/pemeliharaan_sesi.js: sepertiga batas diam, 15-300 detik.
    """
    admin = getattr(request, "_pemeliharaan_admin", False)
    konteks = {"pemeliharaan_admin": admin}
    if admin:
        konteks["pemeliharaan_ping_detik"] = max(15, min(300, settings.MONITORING_IDLE_MENIT * 60 // 3))
    return konteks
