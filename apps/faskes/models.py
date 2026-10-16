from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models.functions import Lower

from apps.core.models import TimeStampedModel


class ScopeRumahSakit(models.TextChoices):
    """Klasifikasi apakah sebuah faskes termasuk cakupan Kredensial PLKK Rumah Sakit.

    Dataset sumber tidak memiliki kolom jenis faskes yang dapat dipercaya dan
    klasifikasi tidak boleh ditebak dari kata kunci pada nama, sehingga semua
    faskes diawali BELUM_DIVERIFIKASI dan ditetapkan oleh admin.
    """

    RUMAH_SAKIT = "RUMAH_SAKIT", "Rumah sakit"
    NON_RUMAH_SAKIT = "NON_RUMAH_SAKIT", "Bukan rumah sakit"
    BELUM_DIVERIFIKASI = "BELUM_DIVERIFIKASI", "Belum diverifikasi"


def scope_eligible(scope):
    """Apakah faskes dengan `scope` ini boleh dipakai membuat Kredensial PLKK Rumah Sakit.

    RUMAH_SAKIT selalu boleh; NON_RUMAH_SAKIT tidak pernah. BELUM_DIVERIFIKASI
    boleh selama settings.KREDENSIAL_IZINKAN_BELUM_DIVERIFIKASI aktif (default);
    nonaktifkan setelah seluruh faskes terverifikasi untuk mode ketat.
    """
    if scope == ScopeRumahSakit.RUMAH_SAKIT:
        return True
    if scope == ScopeRumahSakit.BELUM_DIVERIFIKASI:
        return settings.KREDENSIAL_IZINKAN_BELUM_DIVERIFIKASI
    return False


class Wilayah(TimeStampedModel):
    """Wilayah / Kanwil asal master faskes (mis. "DKI JAKARTA", "JATIM", "SUMBAGUT").

    Tidak ada daftar wilayah yang di-hardcode: wilayah baru cukup ditambahkan
    sebagai baris baru (lewat import atau admin). Master terbaru memuat 11 Kanwil.
    """

    nama = models.CharField("nama", max_length=100)

    class Meta:
        ordering = ["nama"]
        verbose_name = "wilayah"
        verbose_name_plural = "wilayah"
        constraints = [
            # "DKI JAKARTA" dan "dki jakarta" dianggap wilayah yang sama.
            models.UniqueConstraint(Lower("nama"), name="faskes_wilayah_nama_unik"),
        ]

    def __str__(self):
        return self.nama


class KantorCabang(TimeStampedModel):
    """Kantor Cabang (kolom `nama_kantor` pada master) di bawah satu wilayah/Kanwil.

    Hirarki master: Wilayah -> Kantor Cabang -> Faskes. Nama kantor unik per wilayah
    (tanpa membedakan huruf besar/kecil); kantor dengan nama sama di wilayah berbeda
    adalah dua baris berbeda.
    """

    wilayah = models.ForeignKey(Wilayah, verbose_name="wilayah", on_delete=models.PROTECT, related_name="kantor_cabang")
    nama = models.CharField("nama kantor cabang", max_length=100)

    class Meta:
        ordering = ["nama"]
        verbose_name = "kantor cabang"
        verbose_name_plural = "kantor cabang"
        constraints = [
            models.UniqueConstraint("wilayah", Lower("nama"), name="faskes_kantor_wilayah_nama_unik"),
        ]

    def __str__(self):
        return self.nama


class FaskesQuerySet(models.QuerySet):
    def eligible_kredensial_rs(self):
        """Faskes yang boleh dipakai membuat Kredensial PLKK Rumah Sakit."""
        return self.filter(
            scope_rumah_sakit__in=[scope for scope in ScopeRumahSakit.values if scope_eligible(scope)]
        )


class Faskes(TimeStampedModel):
    """Master fasilitas kesehatan.

    Identitas faskes adalah `kode_faskes` (KODE PLKK): pada master terbaru kode unik
    di seluruh 11 Kanwil, sehingga kode dipakai sebagai kunci utama import/rekonsiliasi
    (nama faskes tidak pernah dipakai sebagai kunci). Kode disimpan sebagai teks apa
    adanya karena merupakan identifier, bukan angka. Import ulang tidak membuat baris ganda.

    `kantor` (Kantor Cabang) wajib untuk faskes yang ada di master terbaru. Kosong (NULL)
    hanya pada faskes lama yang tidak ada di master terbaru: record dipertahankan demi
    histori kredensial, tetapi tidak muncul di dropdown pembuatan kredensial.

    Master memuat semua faskes dari sumber (termasuk yang bukan rumah sakit);
    `scope_rumah_sakit` memisahkan master dari faskes yang eligible untuk
    form kredensial rumah sakit. Record tidak pernah dihapus karena klasifikasi.
    """

    objects = FaskesQuerySet.as_manager()

    wilayah = models.ForeignKey(
        Wilayah,
        verbose_name="wilayah",
        on_delete=models.PROTECT,
        related_name="faskes",
    )
    kantor = models.ForeignKey(
        KantorCabang,
        verbose_name="kantor cabang",
        on_delete=models.PROTECT,
        related_name="faskes",
        null=True,
        blank=True,
        help_text="Kosong hanya untuk faskes lama yang tidak ada di master terbaru.",
    )
    kode_faskes = models.CharField("kode faskes", max_length=30)
    nama_faskes = models.CharField("nama faskes", max_length=255)
    scope_rumah_sakit = models.CharField(
        "cakupan rumah sakit",
        max_length=20,
        choices=ScopeRumahSakit.choices,
        default=ScopeRumahSakit.BELUM_DIVERIFIKASI,
        db_index=True,
        help_text="Ditetapkan admin. Import ulang tidak mengubah nilai ini.",
    )

    class Meta:
        ordering = ["nama_faskes"]
        verbose_name = "faskes"
        verbose_name_plural = "faskes"
        constraints = [
            models.UniqueConstraint(fields=["kode_faskes"], name="faskes_kode_unik_nasional"),
            models.CheckConstraint(
                condition=models.Q(scope_rumah_sakit__in=ScopeRumahSakit.values),
                name="faskes_scope_rumah_sakit_valid",
            ),
        ]
        indexes = [
            # Dropdown faskes: filter per wilayah, urut nama.
            models.Index(fields=["wilayah", "nama_faskes"], name="faskes_wilayah_nama_idx"),
            # Dropdown faskes per Kantor Cabang, urut nama.
            models.Index(fields=["kantor", "nama_faskes"], name="faskes_kantor_nama_idx"),
        ]

    def __str__(self):
        return f"{self.nama_faskes} ({self.kode_faskes})"

    def clean(self):
        super().clean()
        if self.kantor_id and self.wilayah_id and self.kantor.wilayah_id != self.wilayah_id:
            raise ValidationError({"kantor": "Kantor cabang harus berada pada wilayah yang sama dengan faskes."})

    @property
    def eligible_kredensial_rs(self):
        return scope_eligible(self.scope_rumah_sakit)

    def label_pilihan(self, nama_ganda):
        """Label dropdown: nama saja, atau nama + kode bila nama dipakai >1 faskes."""
        return str(self) if self.nama_faskes.lower() in nama_ganda else self.nama_faskes


def nama_faskes_ganda(queryset):
    """Nama faskes (huruf kecil) yang dipakai lebih dari satu faskes dalam queryset.

    Contoh di data DKI Jakarta: "RS TEBET" memiliki dua kode berbeda, sehingga
    di dropdown keduanya perlu dibedakan dengan kodenya.
    """
    return set(
        queryset.order_by()
        .annotate(_nama=Lower("nama_faskes"))
        .values("_nama")
        .annotate(_jumlah=models.Count("pk"))
        .filter(_jumlah__gt=1)
        .values_list("_nama", flat=True)
    )
