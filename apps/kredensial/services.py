"""Aturan bisnis kredensial yang dipisahkan dari view/template agar mudah diuji."""

from django.db import IntegrityError, transaction

from apps.aspek_lainnya.models import AspekLainnya
from apps.sarpras.models import AspekSarpras
from apps.sdm.models import AspekSDM

from .models import AspekLegalitas, IdentitasPemilik, IdentitasPLKK, Kredensial, StatusKredensial


class KredensialError(Exception):
    """Aturan pembuatan/perubahan kredensial dilanggar."""


class FaskesTidakEligible(KredensialError):
    pass


class KredensialSudahAda(KredensialError):
    """Faskes + periode sudah memiliki kredensial; revisi (versi baru) tidak dibuat otomatis."""

    def __init__(self, kredensial):
        self.kredensial = kredensial
        super().__init__(
            f"Kredensial untuk {kredensial.nama_faskes_snapshot} periode {kredensial.periode} sudah ada "
            f"(versi {kredensial.versi}). Pembuatan revisi belum tersedia pada tahap ini."
        )


def _kredensial_terakhir(faskes, periode):
    return Kredensial.objects.filter(faskes=faskes, periode=periode).order_by("-versi").first()


@transaction.atomic
def buat_kredensial(*, faskes, periode, dibuat_oleh=None):
    """Buat draft kredensial (versi 1) beserta baris identitas dan aspek (legalitas, SDM, Sarpras, lainnya) kosongnya.

    Menolak faskes yang ditandai bukan rumah sakit, dan faskes + periode yang
    sudah memiliki kredensial (revisi tidak pernah dibuat otomatis).
    """
    if not faskes.eligible_kredensial_rs:
        raise FaskesTidakEligible(
            f"{faskes.nama_faskes} ({faskes.kode_faskes}) ditandai bukan rumah sakit "
            "sehingga tidak dapat dipakai untuk Kredensial PLKK Rumah Sakit."
        )
    ada = _kredensial_terakhir(faskes, periode)
    if ada is not None:
        raise KredensialSudahAda(ada)

    try:
        with transaction.atomic():  # savepoint: gagal unik tidak membatalkan transaksi luar
            kredensial = Kredensial.objects.create(
                faskes=faskes, periode=periode, status=StatusKredensial.DRAFT, dibuat_oleh=dibuat_oleh
            )
    except IntegrityError:
        # Admin lain membuat kredensial yang sama pada saat bersamaan.
        ada = _kredensial_terakhir(faskes, periode)
        if ada is None:
            raise
        raise KredensialSudahAda(ada) from None

    IdentitasPLKK.objects.create(kredensial=kredensial)
    IdentitasPemilik.objects.create(kredensial=kredensial)
    AspekLegalitas.objects.create(kredensial=kredensial)
    AspekSDM.objects.create(kredensial=kredensial)
    AspekSarpras.objects.create(kredensial=kredensial)
    AspekLainnya.objects.create(kredensial=kredensial)
    return kredensial


def tandai_identitas_selesai(kredensial):
    """Maju dari DRAFT ke IN_PROGRESS setelah identitas disimpan lengkap.

    Tidak pernah melangkah lebih jauh dari IN_PROGRESS dan tidak memundurkan
    status yang sudah lebih lanjut. Mengembalikan True bila status berubah.
    """
    if kredensial.status != StatusKredensial.DRAFT:
        return False
    kredensial.status = StatusKredensial.IN_PROGRESS
    kredensial.save(update_fields=["status", "updated_at"])
    return True
