"""Aturan masa berlaku dokumen (fungsi murni, mudah diuji).

Status kedaluwarsa TIDAK disimpan di database: dihitung setiap kali dibaca
terhadap tanggal hari ini (zona waktu settings.TIME_ZONE), sehingga dokumen
yang kemarin masih berlaku otomatis menjadi kedaluwarsa tanpa job terjadwal.
Hanya tanggal yang SUDAH diverifikasi admin yang dipakai; tanggal hasil OCR
tidak pernah menjadi dasar keputusan.
"""

from django.db import models
from django.utils import timezone


def hari_ini():
    """Tanggal hari ini menurut zona waktu aplikasi (Asia/Jakarta). Di-patch pada test."""
    return timezone.localdate()


class StatusBerlaku(models.TextChoices):
    BERLAKU = "BERLAKU", "Masih berlaku"
    EXPIRED = "EXPIRED", "Kedaluwarsa"
    BELUM_DIPASTIKAN = "BELUM_DIPASTIKAN", "Masa berlaku belum dipastikan"


def status_berlaku(tanggal_berakhir, *, tanpa_tanggal_berakhir=False, terverifikasi, tanggal_acuan=None):
    """Status masa berlaku dari data TERVERIFIKASI.

    - belum terverifikasi                 -> BELUM_DIPASTIKAN (hasil OCR tidak dipakai)
    - tanggal_berakhir <  hari ini        -> EXPIRED
    - tanggal_berakhir == hari ini        -> BERLAKU (berlaku sampai akhir hari)
    - tanggal_berakhir >  hari ini        -> BERLAKU
    - tanpa tanggal, dinyatakan admin bahwa dokumen tidak mencantumkan tanggal
      berakhir                            -> BERLAKU
    - tanpa tanggal, belum dinyatakan     -> BELUM_DIPASTIKAN (tidak ditebak)
    """
    if not terverifikasi:
        return StatusBerlaku.BELUM_DIPASTIKAN
    if tanggal_berakhir is None:
        return StatusBerlaku.BERLAKU if tanpa_tanggal_berakhir else StatusBerlaku.BELUM_DIPASTIKAN
    acuan = tanggal_acuan or hari_ini()
    return StatusBerlaku.EXPIRED if tanggal_berakhir < acuan else StatusBerlaku.BERLAKU
