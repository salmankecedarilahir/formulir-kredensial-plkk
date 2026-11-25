"""Pembatas percobaan masuk dashboard monitoring, lintas instance serverless (tabel PercobaanLoginMonitoring).

Pola yang sama dengan apps.kredensial.pin (PIN hapus draft) agar perilakunya sudah dikenal:
- setiap percobaan DICATAT DULU (commit), BARU dihitung -> permintaan paralel ikut terhitung;
- batas per klien (HMAC alamat klien dari `apps.kredensial.pin.kunci_klien`, sehingga aturan alamat klien di VPS ikut berlaku
  otomatis: header IP dari klien tidak dipercaya di luar proxy tepercaya); percobaan yang berhasil dihapus dari hitungan;
- galat penyimpanan (mis. tabel belum di-migrate) -> gagal TERTUTUP: tidak ada yang dapat masuk (503).

Sengaja TIDAK ada batas global: dengan sandi acak panjang, menebak sandi lewat banyak alamat IP tidak praktis, sedangkan batas
global justru membuka jalan bagi pihak lain untuk mengunci administrator yang sah.
"""

import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import Optional

from django.conf import settings
from django.db import DatabaseError
from django.utils import timezone

from apps.kredensial.pin import kunci_akun, kunci_klien

from .models import PercobaanLoginMonitoring

logger = logging.getLogger(__name__)

JENDELA = timedelta(minutes=15)
MAKS_PERCOBAAN_KLIEN = 5
SIMPAN_JEJAK = timedelta(hours=1)

PESAN_TERLALU_BANYAK = "Terlalu banyak percobaan masuk. Coba lagi setelah 15 menit."
PESAN_TIDAK_SIAP = "Halaman masuk belum dapat dipakai karena konfigurasi server belum lengkap."


@dataclass(frozen=True)
class HasilPembatas:
    diizinkan: bool
    status: int = 200
    pesan: str = ""
    percobaan_pk: Optional[int] = None
    jejak: str = ""


def catat_percobaan(request):
    """Catat percobaan masuk lalu putuskan apakah klien ini masih di bawah batas. Tidak pernah mencatat username/sandi."""
    kunci = kunci_klien(request)
    jejak = kunci[:12]
    sekarang = timezone.now()
    try:
        percobaan = PercobaanLoginMonitoring.objects.create(waktu=sekarang, kunci=kunci)
        PercobaanLoginMonitoring.objects.filter(waktu__lt=sekarang - SIMPAN_JEJAK).delete()
        jumlah = PercobaanLoginMonitoring.objects.filter(kunci=kunci, waktu__gte=sekarang - JENDELA).count()
    except DatabaseError:
        logger.exception("Pembatas login monitoring tidak tersedia (tabel belum di-migrate?); masuk ditolak.")
        return HasilPembatas(False, 503, PESAN_TIDAK_SIAP, None, jejak)
    if jumlah > MAKS_PERCOBAAN_KLIEN:
        logger.warning("Percobaan masuk monitoring ditolak pembatas (klien %s: %d dalam %d menit).", jejak, jumlah, JENDELA.seconds // 60)
        return HasilPembatas(False, 429, PESAN_TERLALU_BANYAK, percobaan.pk, jejak)
    return HasilPembatas(True, 200, "", percobaan.pk, jejak)


def hapus_percobaan(percobaan_pk):
    """Percobaan yang berhasil tidak menghabiskan kuota."""
    if percobaan_pk is not None:
        PercobaanLoginMonitoring.objects.filter(pk=percobaan_pk).delete()


# ---------------------------------------------------------------------------
# Pembatas per AKUN (audit keamanan 2026-11-25, kontrol #25)
#
# Pembatas per klien saja dapat dilewati dengan memutar alamat IP (proxy/botnet). Kegagalan juga dihitung per username (HMAC,
# ruang kunci terpisah, tabel yang sama -> tanpa migrasi). Setelah LOGIN_MAKS_GAGAL_PER_AKUN kegagalan dalam JENDELA, username itu
# ditolak (429) dari SEMUA alamat sampai jendela berakhir, termasuk dengan sandi benar. Berlaku sama untuk username yang tidak ada
# (tidak membocorkan keberadaan akun). Konsekuensi yang diterima: pihak lain dapat menunda login akun itu paling lama 15 menit
# per jendela (bukan mengunci permanen); mitigasi jangka panjang = SSO + MFA (docs/SECURITY-HARDENING.md).
# ---------------------------------------------------------------------------


def akun_terkunci(username):
    """True bila username ini sudah melewati batas kegagalan dalam jendela. Galat penyimpanan -> dianggap terkunci (tertutup)."""
    try:
        jumlah = PercobaanLoginMonitoring.objects.filter(
            kunci=kunci_akun(username), waktu__gte=timezone.now() - JENDELA).count()
    except DatabaseError:
        logger.exception("Pembatas per akun tidak tersedia; masuk ditolak.")
        return True
    return jumlah >= settings.LOGIN_MAKS_GAGAL_PER_AKUN


def catat_gagal_akun(username):
    try:
        PercobaanLoginMonitoring.objects.create(waktu=timezone.now(), kunci=kunci_akun(username))
    except DatabaseError:
        logger.exception("Kegagalan masuk per akun tidak dapat dicatat.")


def bersihkan_gagal_akun(username):
    PercobaanLoginMonitoring.objects.filter(kunci=kunci_akun(username)).delete()
