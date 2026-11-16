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

from django.db import DatabaseError
from django.utils import timezone

from apps.kredensial.pin import kunci_klien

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
