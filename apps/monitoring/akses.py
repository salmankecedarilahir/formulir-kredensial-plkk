"""Otorisasi dashboard monitoring: login khusus + izin eksplisit + batas waktu sesi. Terpisah dari cookie `plkk_pemilik`.

Aturan:
- Hanya akun AKTIF yang diberi izin `monitoring.akses_monitoring` SECARA EKSPLISIT (langsung atau lewat grup). Superuser
  tanpa pemberian eksplisit tidak lolos: izin ini sengaja tidak ikut kewenangan implisit superuser.
- Sesi memakai session Django (cookie HttpOnly + Secure di luar DEBUG + SameSite Lax). Sesi monitoring berakhir saat browser
  ditutup, setelah MONITORING_IDLE_MENIT menit tanpa aktivitas, dan paling lama MONITORING_SESI_MAKS_JAM jam sejak masuk.
- Tidak ada parameter `next`: setelah masuk selalu ke dashboard (tidak ada celah pengalihan terbuka).
- Setiap respons monitoring: Cache-Control no-store (never_cache), X-Robots-Tag noindex, Vary: Cookie.
- Tidak ada password/token di URL, localStorage, maupun log.
"""

import logging
import time
from functools import wraps

from django.conf import settings
from django.contrib import messages

from django.contrib.auth.models import Permission
from django.db.models import Q
from django.shortcuts import redirect
from django.utils.cache import add_never_cache_headers, patch_vary_headers

logger = logging.getLogger(__name__)

APP_LABEL = "monitoring"
KODE_IZIN = "akses_monitoring"
KUNCI_MASUK_PADA = "monitoring_masuk_pada"
KUNCI_AKTIVITAS = "monitoring_aktivitas_terakhir"

PESAN_SESI_HABIS = "Sesi monitoring berakhir. Silakan masuk kembali."


def punya_izin(user):
    """Akun aktif dengan izin monitoring yang diberikan secara eksplisit (bukan kewenangan implisit superuser)."""
    if user is None or not user.is_authenticated or not user.is_active:
        return False
    return (
        Permission.objects.filter(content_type__app_label=APP_LABEL, codename=KODE_IZIN)
        .filter(Q(user=user) | Q(group__user=user))
        .exists()
    )


def amankan_respons(response):
    """Tidak boleh disimpan cache (browser/CDN), tidak boleh diindeks mesin pencari, bergantung pada cookie sesi."""
    add_never_cache_headers(response)
    response["X-Robots-Tag"] = "noindex, nofollow, noarchive"
    patch_vary_headers(response, ["Cookie"])
    return response


def halaman_monitoring(view):
    """Terapkan header keamanan pada SEMUA respons view monitoring (termasuk halaman masuk dan pengalihan)."""

    @wraps(view)
    def dibungkus(request, *args, **kwargs):
        return amankan_respons(view(request, *args, **kwargs))

    return dibungkus


def _ke_halaman_masuk():
    return redirect("monitoring:masuk")


def sesi_kedaluwarsa(request, sekarang=None):
    """True bila sesi melewati batas diam (idle) atau batas mutlak sejak masuk. Sesi tanpa penanda dianggap kedaluwarsa."""
    sekarang = time.time() if sekarang is None else sekarang
    masuk_pada = request.session.get(KUNCI_MASUK_PADA)
    terakhir = request.session.get(KUNCI_AKTIVITAS)
    if not isinstance(masuk_pada, (int, float)) or not isinstance(terakhir, (int, float)):
        return True
    if sekarang - terakhir > settings.MONITORING_IDLE_MENIT * 60:
        return True
    return sekarang - masuk_pada > settings.MONITORING_SESI_MAKS_JAM * 3600


def mulai_sesi(request):
    """Dipanggil tepat setelah `login()` berhasil (kunci sesi sudah diputar): penanda waktu + berakhir saat browser ditutup."""
    sekarang = time.time()
    request.session[KUNCI_MASUK_PADA] = sekarang
    request.session[KUNCI_AKTIVITAS] = sekarang
    request.session.set_expiry(0)


def monitoring_wajib(view):
    """Wajib login + izin monitoring. Selain itu: dialihkan ke halaman masuk monitoring (tidak pernah menampilkan data)."""

    @wraps(view)
    def dibungkus(request, *args, **kwargs):
        if not punya_izin(request.user):
            return _ke_halaman_masuk()
        if sesi_kedaluwarsa(request):
            logger.info("Sesi monitoring berakhir (akun %s).", request.user.pk)
            from .autentikasi import sesi_berakhir  # impor malas: autentikasi mengimpor modul ini
            from .models import LogAutentikasi

            sesi_berakhir(request, LogAutentikasi.PINTU_MONITORING)
            messages.warning(request, PESAN_SESI_HABIS)
            return _ke_halaman_masuk()
        request.session[KUNCI_AKTIVITAS] = time.time()
        return view(request, *args, **kwargs)

    return dibungkus
