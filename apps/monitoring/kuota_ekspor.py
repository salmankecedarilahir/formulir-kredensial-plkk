"""Short budget transactions; request attempts and file-length reservations are independent."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from .ekspor_data import MAX_FILE, MIB
from .models import EksporMonitoring, KuotaAkunEkspor, KuotaInventarisEkspor

REQUEST_INVENTARIS = 18_000
BYTE_INVENTARIS = 1024 * MIB
REQUEST_AKUN = 24_000
BYTE_AKUN = 1536 * MIB
JENDELA = timedelta(hours=2)


@dataclass(frozen=True)
class Ditolak:
    kode: str
    hingga: datetime | None = None


def _catat(akun_id, job, ukuran=None):
    peek, _ = KuotaAkunEkspor.objects.get_or_create(akun_id=akun_id)
    if ukuran is None and peek.request >= REQUEST_AKUN and peek.hingga > timezone.now():
        return Ditolak("KUOTA_REQUEST_AKUN", peek.hingga)  # no writes for repeated rejections
    with transaction.atomic():
        qs = KuotaAkunEkspor.objects.filter(pk=akun_id)
        # Write first: PostgreSQL locks only this quota row; SQLite serializes the writer before any reads.
        qs.update(request=F("request"))
        akun = qs.get()
        sekarang = timezone.now()
        if akun.hingga <= sekarang:
            akun.hingga, akun.request, akun.byte = sekarang + JENDELA, 0, 0

        if ukuran is None:
            if akun.request >= REQUEST_AKUN:
                return Ditolak("KUOTA_REQUEST_AKUN", akun.hingga)
            # Even a failed lookup, busy lease or rejected byte reservation costs one request.
            akun.request += 1
            akun.save(update_fields=["hingga", "request", "byte"])
        elif akun.byte + ukuran > BYTE_AKUN:
            return Ditolak("KUOTA_BYTE_AKUN", akun.hingga)

        if job is None:
            return None
        hidup = EksporMonitoring.objects.select_for_update().filter(
            pk=job.pk, akun_id=akun_id, berakhir__gt=sekarang).only("berakhir").first()
        if hidup is None:
            return Ditolak("BAGIAN_TIDAK_TERSEDIA")
        inventaris, _ = KuotaInventarisEkspor.objects.get_or_create(ekspor=hidup)
        if ukuran is None:
            if inventaris.request >= REQUEST_INVENTARIS:
                return Ditolak("KUOTA_REQUEST_INVENTARIS", hidup.berakhir)
            inventaris.request += 1
            inventaris.save(update_fields=["request"])
        else:
            if inventaris.byte + ukuran > BYTE_INVENTARIS:
                return Ditolak("KUOTA_BYTE_INVENTARIS", hidup.berakhir)
            akun.byte += ukuran
            inventaris.byte += ukuran
            akun.save(update_fields=["hingga", "request", "byte"])
            inventaris.save(update_fields=["byte"])
    return None


def hitung_request(akun_id, job):
    return _catat(akun_id, job)


def reservasi_byte(akun_id, job, ukuran):
    """Charge the entire known file length before opening storage; never refund partial transfers."""
    if job is None or not 0 < ukuran <= MAX_FILE:
        raise ValueError("Reservasi byte tidak sah.")
    return _catat(akun_id, job, ukuran)
