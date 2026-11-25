"""Jejak audit autentikasi administrator (model LogAutentikasi). Dipakai halaman masuk/keluar Monitoring dan pemeliharaan.

Aturan:
- Masuk BERHASIL wajib tercatat. Bila pencatatan gagal (mis. tabel belum di-migrate), login DIBATALKAN (gagal tertutup):
  akses administrator tanpa jejak tidak diizinkan.
- Peristiwa lain (gagal, ditolak pembatas, keluar, sesi berakhir) dicatat sebaik mungkin; kegagalan pencatatan hanya ditulis ke log
  aplikasi dan tidak mengubah respons (respons itu sendiri sudah menolak akses).
- Username hanya disimpan bila memang akun terdaftar (dicari persis); teks yang diketik untuk akun tak dikenal tidak disimpan.
"""

import hashlib
import logging

from django.contrib.auth import get_user_model
from django.db import DatabaseError

from apps.kredensial.pin import kunci_klien, sidik_agen

from .models import LogAutentikasi

logger = logging.getLogger(__name__)


class AuditTidakTersedia(Exception):
    """Jejak audit masuk berhasil tidak dapat ditulis; login harus dibatalkan."""


def _akun_terdaftar(username):
    if not username:
        return None
    User = get_user_model()
    return User.objects.filter(**{User.USERNAME_FIELD: username}).only("pk", User.USERNAME_FIELD).first()


def _sidik_sesi(request):
    key = getattr(getattr(request, "session", None), "session_key", None) or ""
    return hashlib.sha256(key.encode()).hexdigest()[:16] if key else ""


def catat(request, kejadian, pintu, *, user=None, username=None, wajib=False):
    """Tulis satu baris audit. `wajib=True` -> lempar AuditTidakTersedia bila gagal (dipakai untuk masuk berhasil)."""
    try:
        akun = user if user is not None and getattr(user, "pk", None) else _akun_terdaftar(username)
        LogAutentikasi.objects.create(
            kejadian=kejadian, pintu=pintu, akun=akun, akun_username=akun.get_username() if akun else "",
            klien=kunci_klien(request), agen=sidik_agen(request),
            sesi=_sidik_sesi(request) if kejadian == LogAutentikasi.MASUK_BERHASIL else "",
        )
    except DatabaseError:
        logger.exception("Jejak audit autentikasi tidak dapat ditulis (%s, %s).", pintu, kejadian)
        if wajib:
            raise AuditTidakTersedia from None
