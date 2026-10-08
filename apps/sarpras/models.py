"""Model Aspek Sarana dan Prasarana (Tahap 5).

  AspekSarpras  1-1 Kredensial: satu field per butir katalog (apps/sarpras/katalog.py), masing-masing
                BELUM_DIJAWAB atau salah satu kode pilihan butir tersebut (dijaga form, service, dan
                CHECK constraint database). `nilai_aspek_b` + `rincian_nilai` = catatan hasil
                "Simpan & Lanjutkan" terakhir; dikosongkan lagi bila draft disimpan.
  LogSarpras    jejak audit append-only setiap penyimpanan: field yang berubah (lama -> baru),
                aksi (draft/lanjut), nilai b yang dicatat, siapa, kapan.

Aturan nilai ada di apps/scoring/sarpras.py, alur simpan di apps/sarpras/services.py.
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


class AspekSarpras(TimeStampedModel):
    """Bagian "C. Aspek Sarana dan Prasarana": jawaban per butir, urut sesuai formulir (`ITEM`)."""

    ITEM = katalog.ITEM

    kredensial = models.OneToOneField(
        Kredensial, verbose_name="kredensial", on_delete=models.CASCADE, related_name="aspek_sarpras"
    )

    # Bangunan
    kepemilikan = _field_jawaban("kepemilikan")
    berada_di_jalan_utama = _field_jawaban("berada_di_jalan_utama")
    akses_jalan = _field_jawaban("akses_jalan")
    dilewati_kendaraan_umum = _field_jawaban("dilewati_kendaraan_umum")
    tempat_parkir = _field_jawaban("tempat_parkir")
    sarana_air_bersih = _field_jawaban("sarana_air_bersih")
    genset = _field_jawaban("genset")
    dokumen_sppl = _field_jawaban("dokumen_sppl")
    # Ruangan
    ruang_tunggu = _field_jawaban("ruang_tunggu")
    ruang_pendaftaran = _field_jawaban("ruang_pendaftaran")
    ruang_pemeriksaan = _field_jawaban("ruang_pemeriksaan")
    ruang_gawat_darurat = _field_jawaban("ruang_gawat_darurat")
    ruang_rawat_jalan = _field_jawaban("ruang_rawat_jalan")
    ruang_rawat_inap = _field_jawaban("ruang_rawat_inap")
    ruang_operasi = _field_jawaban("ruang_operasi")
    ruang_rawat_intensif = _field_jawaban("ruang_rawat_intensif")
    ruang_radiologi = _field_jawaban("ruang_radiologi")
    ruang_laboratorium = _field_jawaban("ruang_laboratorium")
    ruang_apotek_farmasi = _field_jawaban("ruang_apotek_farmasi")
    ruang_rehabilitasi_medik = _field_jawaban("ruang_rehabilitasi_medik")
    ruang_pengelolaan_limbah = _field_jawaban("ruang_pengelolaan_limbah")
    kamar_jenazah = _field_jawaban("kamar_jenazah")
    ruang_administrasi_manajemen = _field_jawaban("ruang_administrasi_manajemen")
    ruang_rekam_medis = _field_jawaban("ruang_rekam_medis")
    toilet_pasien = _field_jawaban("toilet_pasien")
    kantin = _field_jawaban("kantin")
    ruang_ibadah = _field_jawaban("ruang_ibadah")
    # Prasarana di ruang tunggu
    dispenser_air_mineral = _field_jawaban("dispenser_air_mineral")
    pendingin_ruangan = _field_jawaban("pendingin_ruangan")
    tempat_sampah_medis = _field_jawaban("tempat_sampah_medis")
    tempat_sampah_non_medis = _field_jawaban("tempat_sampah_non_medis")
    televisi = _field_jawaban("televisi")
    koran_majalah = _field_jawaban("koran_majalah")
    sistem_antrian = _field_jawaban("sistem_antrian")
    sistem_kepuasan_pelayanan = _field_jawaban("sistem_kepuasan_pelayanan")
    jaringan_internet_wifi = _field_jawaban("jaringan_internet_wifi")
    # Prasarana lainnya
    ambulans = _field_jawaban("ambulans")
    instalasi_gas_medik = _field_jawaban("instalasi_gas_medik")
    apar = _field_jawaban("apar")
    # Layanan tambahan lainnya
    homecare = _field_jawaban("homecare")
    telemedicine = _field_jawaban("telemedicine")
    pendaftaran_antrian_daring = _field_jawaban("pendaftaran_antrian_daring")

    nilai_aspek_b = models.PositiveSmallIntegerField("Nilai Aspek (b) tercatat", null=True, blank=True)
    rincian_nilai = models.JSONField("rincian nilai tercatat", default=dict, blank=True)
    dinilai_pada = models.DateTimeField("dinilai pada", null=True, blank=True)
    dinilai_oleh = _fk_user("dinilai oleh")
    diperbarui_oleh = _fk_user("terakhir diperbarui oleh")

    class Meta:
        verbose_name = "aspek sarana dan prasarana"
        verbose_name_plural = "aspek sarana dan prasarana"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(**{f"{kode}__in": katalog.nilai_sah(kode)}), name=f"aspeksarpras_{kode}_valid"
            )
            for kode in katalog.ITEM
        ]

    def __str__(self):
        return f"Aspek Sarana dan Prasarana - {self.kredensial}"

    def jawaban(self):
        """{kode butir: kode pilihan} untuk semua butir, urut sesuai formulir."""
        return {kode: getattr(self, kode) for kode in self.ITEM}

    def belum_dijawab(self):
        return [kode for kode, nilai in self.jawaban().items() if nilai == katalog.BELUM_DIJAWAB]


class AksiLogSarpras(models.TextChoices):
    SIMPAN_DRAFT = "SIMPAN_DRAFT", "Simpan Draft"
    SIMPAN_LANJUT = "SIMPAN_LANJUT", "Simpan & Lanjutkan"


class LogSarpras(_AppendOnlyModel):
    """Jejak audit penyimpanan Aspek Sarpras (append-only).

    `perubahan` = {kode butir: [jawaban lama, jawaban baru]} hanya untuk butir yang berubah.
    """

    kredensial = models.ForeignKey(
        Kredensial, verbose_name="kredensial", on_delete=models.PROTECT, related_name="log_sarpras"
    )
    aksi = models.CharField("aksi", max_length=20, choices=AksiLogSarpras.choices)
    perubahan = models.JSONField("perubahan jawaban", default=dict, blank=True)
    nilai_aspek_b = models.PositiveSmallIntegerField("Nilai Aspek (b) dicatat", null=True, blank=True)
    nilai_sebelumnya = models.PositiveSmallIntegerField("Nilai Aspek (b) tercatat sebelumnya", null=True, blank=True)
    oleh = _fk_user("oleh")
    pada = models.DateTimeField("pada", default=timezone.now)

    class Meta:
        ordering = ["-pk"]
        verbose_name = "log sarana dan prasarana"
        verbose_name_plural = "log sarana dan prasarana"
        constraints = [
            models.CheckConstraint(condition=models.Q(aksi__in=AksiLogSarpras.values), name="logsarpras_aksi_valid"),
        ]

    def __str__(self):
        return f"{self.get_aksi_display()} - {self.kredensial} ({self.pada:%Y-%m-%d %H:%M})"
