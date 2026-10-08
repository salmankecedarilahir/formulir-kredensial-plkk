"""Model Aspek Lainnya (Tahap 6).

  AspekLainnya     1-1 Kredensial: satu field per butir katalog (apps/aspek_lainnya/katalog.py), masing-masing
                   BELUM_DIJAWAB atau salah satu kode pilihan butir tersebut (dijaga form, service, dan
                   CHECK constraint database). `nilai_aspek_c` + `rincian_nilai` = catatan hasil
                   "Simpan & Lanjutkan" terakhir; dikosongkan lagi bila draft disimpan.
  LogAspekLainnya  jejak audit append-only setiap penyimpanan: field yang berubah (lama -> baru),
                   aksi (draft/lanjut), nilai c yang dicatat, siapa, kapan.

Aturan nilai ada di apps/scoring/aspek_lainnya.py, alur simpan di apps/aspek_lainnya/services.py.
"""

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedModel
from apps.documents.models import _AppendOnlyModel
from apps.kredensial.models import Kredensial

from . import katalog


def _field_jawaban(kode):
    return models.CharField(
        katalog.BUTIR[kode].label, max_length=20, choices=katalog.pilihan_field(kode), default=katalog.BELUM_DIJAWAB
    )


def _fk_user(teks):
    return models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name=teks, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )


class AspekLainnya(TimeStampedModel):
    """Bagian "D. Aspek Lainnya": jawaban per butir, urut sesuai formulir (`ITEM`)."""

    ITEM = katalog.ITEM

    kredensial = models.OneToOneField(
        Kredensial, verbose_name="kredensial", on_delete=models.CASCADE, related_name="aspek_lainnya"
    )

    standar_pelayanan = _field_jawaban("standar_pelayanan")
    prosedur_administrasi_pelaporan = _field_jawaban("prosedur_administrasi_pelaporan")
    kesediaan_aplikasi_plkk = _field_jawaban("kesediaan_aplikasi_plkk")
    kesediaan_logo_media_informasi = _field_jawaban("kesediaan_logo_media_informasi")

    nilai_aspek_c = models.PositiveSmallIntegerField("Nilai Aspek (c) tercatat", null=True, blank=True)
    rincian_nilai = models.JSONField("rincian nilai tercatat", default=dict, blank=True)
    dinilai_pada = models.DateTimeField("dinilai pada", null=True, blank=True)
    dinilai_oleh = _fk_user("dinilai oleh")
    diperbarui_oleh = _fk_user("terakhir diperbarui oleh")

    class Meta:
        verbose_name = "aspek lainnya"
        verbose_name_plural = "aspek lainnya"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(**{f"{kode}__in": katalog.nilai_sah(kode)}), name=f"aspeklainnya_{kode}_valid"
            )
            for kode in katalog.ITEM
        ]

    def __str__(self):
        return f"Aspek Lainnya - {self.kredensial}"

    def jawaban(self):
        """{kode butir: kode pilihan} untuk semua butir, urut sesuai formulir."""
        return {kode: getattr(self, kode) for kode in self.ITEM}

    def belum_dijawab(self):
        return [kode for kode, nilai in self.jawaban().items() if nilai == katalog.BELUM_DIJAWAB]


class AksiLogAspekLainnya(models.TextChoices):
    SIMPAN_DRAFT = "SIMPAN_DRAFT", "Simpan Draft"
    SIMPAN_LANJUT = "SIMPAN_LANJUT", "Simpan & Lanjutkan"


class LogAspekLainnya(_AppendOnlyModel):
    """Jejak audit penyimpanan Aspek Lainnya (append-only).

    `perubahan` = {kode butir: [jawaban lama, jawaban baru]} hanya untuk butir yang berubah.
    """

    kredensial = models.ForeignKey(
        Kredensial, verbose_name="kredensial", on_delete=models.PROTECT, related_name="log_aspek_lainnya"
    )
    aksi = models.CharField("aksi", max_length=20, choices=AksiLogAspekLainnya.choices)
    perubahan = models.JSONField("perubahan jawaban", default=dict, blank=True)
    nilai_aspek_c = models.PositiveSmallIntegerField("Nilai Aspek (c) dicatat", null=True, blank=True)
    nilai_sebelumnya = models.PositiveSmallIntegerField("Nilai Aspek (c) tercatat sebelumnya", null=True, blank=True)
    oleh = _fk_user("oleh")
    pada = models.DateTimeField("pada", default=timezone.now)

    class Meta:
        ordering = ["-pk"]
        verbose_name = "log aspek lainnya"
        verbose_name_plural = "log aspek lainnya"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(aksi__in=AksiLogAspekLainnya.values), name="logaspeklainnya_aksi_valid"
            ),
        ]

    def __str__(self):
        return f"{self.get_aksi_display()} - {self.kredensial} ({self.pada:%Y-%m-%d %H:%M})"
