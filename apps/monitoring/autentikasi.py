"""Satu alur masuk administrator untuk dua pintu: halaman masuk Monitoring dan halaman masuk pemeliharaan.

Urutan (audit keamanan 2026-11-25, kontrol #5/#24/#25/#33):
1. pembatas per KLIEN (tercatat dulu, lalu dihitung; galat tabel -> 503 tertutup);
2. pembatas per AKUN (username di-HMAC; berlaku juga untuk username tak dikenal -> tanpa enumerasi);
3. authenticate() + syarat akun pintu itu (izin eksplisit / allowlist);
4. login() memutar kunci sesi, penanda waktu sesi, lalu jejak audit MASUK_BERHASIL WAJIB tertulis (gagal -> logout + 503).
Setiap penolakan/kegagalan dicatat di LogAutentikasi (tanpa sandi dan tanpa teks username untuk akun tak dikenal).
"""

import logging
from dataclasses import dataclass
from typing import Optional

from django.contrib.auth import authenticate, login, logout

from . import audit, pembatas
from .akses import mulai_sesi
from .forms import FormMasuk
from .models import LogAutentikasi

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class HasilMasuk:
    user: Optional[object] = None
    pesan: Optional[str] = None  # None = kegagalan kredensial biasa (pemanggil memakai pesan generiknya sendiri)
    status: int = 200


def proses_masuk(request, *, pintu, boleh, label):
    """Jalankan alur masuk POST. `boleh(user)` = syarat akun untuk pintu ini; `label` hanya untuk pesan log."""
    hasil = pembatas.catat_percobaan(request)
    if not hasil.diizinkan:
        if hasil.status == 429:
            audit.catat(request, LogAutentikasi.DITOLAK_PEMBATAS_KLIEN, pintu)
        return HasilMasuk(None, hasil.pesan, hasil.status)

    form = FormMasuk(request.POST)
    if form.is_valid():
        username = form.cleaned_data["username"]
        if pembatas.akun_terkunci(username):
            audit.catat(request, LogAutentikasi.DITOLAK_PEMBATAS_AKUN, pintu, username=username)
            logger.warning("Login %s ditolak pembatas akun (klien %s).", label, hasil.jejak)
            return HasilMasuk(None, pembatas.PESAN_TERLALU_BANYAK, 429)
        user = authenticate(request, username=username, password=form.cleaned_data["password"])
        if user is not None and boleh(user):
            login(request, user)  # memutar kunci sesi (cegah session fixation)
            mulai_sesi(request)
            try:
                audit.catat(request, LogAutentikasi.MASUK_BERHASIL, pintu, user=user, wajib=True)
            except audit.AuditTidakTersedia:
                logout(request)
                return HasilMasuk(None, pembatas.PESAN_TIDAK_SIAP, 503)
            pembatas.hapus_percobaan(hasil.percobaan_pk)
            pembatas.bersihkan_gagal_akun(username)
            logger.info("Login %s berhasil (akun %s, klien %s).", label, user.pk, hasil.jejak)
            return HasilMasuk(user)
    else:
        username = str(request.POST.get("username", "")).strip()[:150]
    if username:
        pembatas.catat_gagal_akun(username)
    audit.catat(request, LogAutentikasi.MASUK_GAGAL, pintu, username=username)
    # Sengaja tidak mencatat username/sandi yang diketik ke log aplikasi (bisa saja sandi yang salah masuk kolom username).
    logger.warning("Login %s gagal (klien %s).", label, hasil.jejak)
    return HasilMasuk(None, None, 200)


def keluar(request, pintu):
    """Logout + jejak audit (sebelum sesi dihapus, agar akun masih diketahui)."""
    user = request.user if getattr(request, "user", None) is not None and request.user.is_authenticated else None
    if user is not None:
        audit.catat(request, LogAutentikasi.KELUAR, pintu, user=user)
    logout(request)


def sesi_berakhir(request, pintu):
    """Logout karena batas diam/mutlak + jejak audit."""
    user = request.user if getattr(request, "user", None) is not None and request.user.is_authenticated else None
    if user is not None:
        audit.catat(request, LogAutentikasi.SESI_BERAKHIR, pintu, user=user)
    logout(request)
