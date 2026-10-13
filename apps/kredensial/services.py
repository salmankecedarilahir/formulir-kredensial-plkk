"""Aturan bisnis kredensial yang dipisahkan dari view/template agar mudah diuji."""

from django.db import IntegrityError, transaction
from django.utils import timezone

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


def tetapkan_status_dokumen_akhir(kredensial, *, terbaru_bertanda_tangan):
    """Status kredensial menurut dokumen akhir (export PDF resmi + PDF bertanda tangan).

    Dipanggil oleh apps.export_pdf.services HANYA setelah export / upload PDF bertanda tangan berhasil, di dalam
    transaksi yang sama dengan baris export/revisi barunya (gagal -> rollback, status tidak berubah).

    - export berhasil (versi baru = terbaru, dibuat dari data SAAT INI) -> WAITING_SIGNED_DOCUMENT ("Menunggu PDF
      bertanda tangan"), dari status apa pun
    - versi export TERBARU sudah punya PDF bertanda tangan -> COMPLETED ("Selesai"), HANYA bila status saat ini
      WAITING_SIGNED_DOCUMENT, yaitu data belum diedit sejak export terakhir (lihat tandai_data_berubah). Upload untuk
      versi lama, atau saat data sudah diedit (IN_PROGRESS), tidak menyelesaikan kredensial.

    Riwayat export dan PDF bertanda tangan tidak disentuh. Save Draft / Review tidak memanggil fungsi ini.
    Mengembalikan True bila status berubah.
    """
    if terbaru_bertanda_tangan and kredensial.status != StatusKredensial.WAITING_SIGNED_DOCUMENT:
        return False  # COMPLETED hanya dari WAITING (sudah COMPLETED: tidak ada yang perlu diubah)
    target = StatusKredensial.COMPLETED if terbaru_bertanda_tangan else StatusKredensial.WAITING_SIGNED_DOCUMENT
    if kredensial.status == target:
        return False
    kredensial.status = target
    kredensial.save(update_fields=["status", "updated_at"])
    return True


STATUS_DOKUMEN_AKHIR = (StatusKredensial.WAITING_SIGNED_DOCUMENT, StatusKredensial.COMPLETED)


def tandai_data_berubah(kredensial):
    """TITIK SENTRAL: data kredensial berubah setelah dokumen akhir dibuat -> status kembali IN_PROGRESS.

    Dipanggil service tiap section (Identitas, Legalitas + dokumennya, SDM, Sarpras, Aspek Lainnya) HANYA setelah
    perubahan data yang memengaruhi PDF/Review benar-benar tersimpan, di dalam transaksi penyimpanan yang sama
    (validasi/DB gagal -> rollback, status tidak berubah). Hanya WAITING_SIGNED_DOCUMENT dan COMPLETED yang diubah
    (DRAFT, IN_PROGRESS, READY_FOR_EXPORT tidak disentuh). Riwayat export/PDF bertanda tangan tidak disentuh:
    hanya `Kredensial.status` saat ini yang berubah. UPDATE bersyarat, aman terhadap objek `kredensial` yang basi.
    Mengembalikan True bila status berubah.
    """
    diubah = Kredensial.objects.filter(pk=kredensial.pk, status__in=STATUS_DOKUMEN_AKHIR).update(
        status=StatusKredensial.IN_PROGRESS, updated_at=timezone.now()
    )
    if diubah:
        kredensial.status = StatusKredensial.IN_PROGRESS
    return bool(diubah)
