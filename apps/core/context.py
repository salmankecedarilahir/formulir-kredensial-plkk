"""Context processor: tandai halaman yang dilayani kepada akun allowlist selama mode pemeliharaan."""

from django.conf import settings


def _boleh_tautan_aplikasi(request):
    """True bila sesi administrator pemeliharaan yang SAH (akun allowlist, belum kedaluwarsa) sedang melihat halaman ini."""
    from apps.core import pemeliharaan

    if not pemeliharaan.aktif() or not hasattr(request, "session"):  # tanpa sesi (mis. request sintetis) tidak ada sesi sah
        return False
    if not pemeliharaan.akun_diizinkan(getattr(request, "user", None)):
        return False
    from apps.monitoring.akses import sesi_kedaluwarsa  # impor malas (siklus impor saat settings dimuat)

    return not sesi_kedaluwarsa(request)


def pemeliharaan_admin(request):
    """Variabel template untuk sesi administrator selama pemeliharaan.

    - `pemeliharaan_admin`: request ini lolos pemeliharaan sebagai akun allowlist pada halaman aplikasi (diset middleware).
    - `pemeliharaan_ping_detik`: jeda ping static/js/pemeliharaan_sesi.js (sepertiga batas diam, 15-300 detik).
    - `pemeliharaan_tautan_aplikasi`: halaman Monitoring menampilkan tautan kembali ke aplikasi Kredensialing PLKK. Hanya untuk
      sesi administrator yang sah selama pemeliharaan; di luar itu Monitoring tetap mandiri tanpa tautan ke situs publik.
    """
    admin = getattr(request, "_pemeliharaan_admin", False)
    konteks = {"pemeliharaan_admin": admin, "pemeliharaan_tautan_aplikasi": admin or _boleh_tautan_aplikasi(request)}
    if admin:
        konteks["pemeliharaan_ping_detik"] = max(15, min(300, settings.MONITORING_IDLE_MENIT * 60 // 3))
    return konteks
