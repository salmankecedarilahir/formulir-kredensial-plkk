from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from apps.core.models import TimeStampedModel
from . import katalog


class FormulirPratama(TimeStampedModel):
    kredensial = models.OneToOneField("kredensial.Kredensial", on_delete=models.PROTECT, related_name="pratama")
    versi_katalog = models.CharField(max_length=64, default=katalog.VERSI, editable=False)
    identitas = models.JSONField(default=dict, blank=True)
    jawaban = models.JSONField(default=dict, blank=True)
    selesai = models.BooleanField(default=False)
    revisi = models.PositiveIntegerField(default=0)
    disimpan_oleh = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                    on_delete=models.SET_NULL, related_name="+")
    # Rekap SIP Dokter (sdm.DokterRekapSIP) dikonfirmasi admin: dasar jawaban Ya SIP dan isian dokter umum/spesialis.
    rekap_dikonfirmasi_pada = models.DateTimeField("rekap SIP dikonfirmasi pada", null=True, blank=True)
    rekap_dikonfirmasi_oleh = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                              on_delete=models.SET_NULL, related_name="+",
                                              verbose_name="rekap SIP dikonfirmasi oleh")

    def clean(self):
        super().clean()
        from .services import jenis_sah
        if self.kredensial.jenis_formulir != "PRATAMA" or not jenis_sah(self.kredensial):
            raise ValidationError("Formulir Pratama hanya untuk kredensial Pratama yang terverifikasi.")
        if self.versi_katalog != katalog.VERSI:
            raise ValidationError("Versi katalog berbeda; jangan menilai ulang dengan katalog lain.")
        from .scoring import hitung
        hitung(self.jawaban)
        if not isinstance(self.identitas, dict) or set(self.identitas) - {i["kode"] for i in (*katalog.IDENTITAS, *katalog.PENGESAHAN)}:
            raise ValidationError("Field identitas tidak dikenal.")
