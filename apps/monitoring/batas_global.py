"""Lease stream nasional; klaim memakai satu UPDATE atomik per slot, tanpa transaksi panjang."""
import uuid
from datetime import timedelta

from django.utils import timezone

from .models import SlotGlobalEkspor

MAX_STREAM = 2
MASA_LEASE = timedelta(seconds=65)  # lebih panjang dari maxDuration 60 detik konfigurasi Vercel


def ambil():
    claim = uuid.uuid4()
    for nomor in range(1, MAX_STREAM + 1):
        SlotGlobalEkspor.objects.get_or_create(nomor=nomor)
        sekarang = timezone.now()
        if SlotGlobalEkspor.objects.filter(nomor=nomor, sampai__lte=sekarang).update(
                sampai=sekarang + MASA_LEASE, klaim=claim):
            return claim
    return None


def lepas(claim):
    SlotGlobalEkspor.objects.filter(klaim=claim).update(sampai=timezone.now(), klaim=None)
