import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from apps.core.models import TimeStampedModel
from apps.kredensial.models import PERIODE_MAX, PERIODE_MIN
from . import katalog
from .validators import kunci_nama, nama_bersih


class KredensialPLKB(TimeStampedModel):
    """Dokumen PLKB mandiri; bukan Faskes atau Kredensial RS/Pratama dan tidak mempunyai kode faskes."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    wilayah = models.ForeignKey("faskes.Wilayah", on_delete=models.PROTECT, related_name="kredensial_plkb")
    kantor = models.ForeignKey("faskes.KantorCabang", on_delete=models.PROTECT, related_name="kredensial_plkb")
    nama = models.CharField("Nama PLKB / Faskes", max_length=255)
    nama_kunci = models.CharField(max_length=64, editable=False)
    wilayah_snapshot = models.CharField(max_length=100, editable=False)
    kantor_snapshot = models.CharField(max_length=100, editable=False)
    periode = models.PositiveSmallIntegerField(validators=[MinValueValidator(PERIODE_MIN), MaxValueValidator(PERIODE_MAX)])
    # Nomor urut pengajuan untuk Kantor Cabang + nama (dinormalisasi) + periode yang sama: 1, 2, 3, ... (services.buat).
    # db_default=1: baris lama dan INSERT dari kode versi sebelumnya (tidak mengenal kolom ini) bernilai 1.
    nomor_pengajuan = models.PositiveSmallIntegerField(default=1, db_default=1, editable=False)
    pemilik_browser = models.CharField(max_length=64, null=True, blank=True, editable=False, db_index=True)
    dibuat_oleh = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    disimpan_oleh = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    versi_katalog = models.CharField(max_length=64, default=katalog.VERSI, editable=False)
    identitas = models.JSONField(default=dict, blank=True)
    jawaban = models.JSONField(default=dict, blank=True)
    selesai = models.BooleanField(default=False)
    revisi = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-created_at", "-pk"]
        verbose_name = "kredensial PLKB"
        constraints = [
            models.UniqueConstraint(fields=["kantor", "nama_kunci", "periode", "nomor_pengajuan"],
                                    name="plkb_kantor_nama_periode_nomor_unik"),
            models.CheckConstraint(condition=models.Q(nomor_pengajuan__gte=1), name="plkb_nomor_pengajuan_positif"),
            models.CheckConstraint(condition=models.Q(periode__gte=PERIODE_MIN, periode__lte=PERIODE_MAX), name="plkb_periode_valid"),
        ]

    def save(self, *args, **kwargs):
        if self._state.adding:
            self.nama = nama_bersih(self.nama)
            self.nama_kunci = kunci_nama(self.nama)
            self.wilayah_snapshot = self.wilayah.nama
            self.kantor_snapshot = self.kantor.nama
        super().save(*args, **kwargs)

    def clean(self):
        super().clean()
        if self._state.adding:
            self.nama = nama_bersih(self.nama)
            self.nama_kunci = kunci_nama(self.nama)
            if self.kantor_id and self.kantor.wilayah_id != self.wilayah_id:
                raise ValidationError("Kantor Cabang tidak berada pada Kanwil yang dipilih.")
            from apps.faskes.models import Wilayah
            if not Wilayah.objects.pilihan().filter(pk=self.wilayah_id).exists():
                raise ValidationError("Kanwil tidak tersedia untuk PLKB.")
        if self.versi_katalog != katalog.VERSI:
            raise ValidationError("Versi katalog PLKB berbeda; isian tidak dinilai ulang otomatis.")
        from .scoring import hitung
        hitung(self.jawaban)
        if not isinstance(self.identitas, dict) or set(self.identitas) - {i["kode"] for i in (*katalog.IDENTITAS, *katalog.PENGESAHAN)}:
            raise ValidationError("Field identitas PLKB tidak dikenal.")

    @property
    def status(self):
        return "READY_FOR_EXPORT" if self.selesai else "IN_PROGRESS" if self.revisi else "DRAFT"

    def get_status_display(self):
        return {"READY_FOR_EXPORT": "Siap export PDF", "IN_PROGRESS": "Sedang diisi", "DRAFT": "Draft"}[self.status]

    def __str__(self):
        return f"{self.nama} — {self.periode}"
