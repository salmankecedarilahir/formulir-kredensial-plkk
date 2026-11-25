from django.db import models
from django.contrib.auth.models import AbstractUser


class User(AbstractUser):
    """User aplikasi.

    Dibuat sebagai custom user model sejak awal (rekomendasi Django) agar role
    Rumah Sakit / BPJS dapat ditambahkan nanti tanpa migrasi user model yang
    rumit. Aplikasi demo tidak memakai login; User dipakai Django admin internal dan aktor audit sistem
    (apps/accounts/aktor.py).
    """

    class Meta(AbstractUser.Meta):
        verbose_name = "user"
        verbose_name_plural = "user"


class PenugasanAkses(models.Model):
    """Penugasan akses (RBAC) seorang pengguna login ke cakupan organisasi: Kantor Cabang, Kanwil, atau Kantor Pusat.

    Dipakai hanya bila RBAC_CABANG_AKTIF dan AUTH_WAJIB hidup (apps.accounts.cakupan). Satu pengguna = satu penugasan.
    - KC     : wajib `kantor` (dan `wilayah` = Kanwil kantor itu); melihat & mengisi pengajuan faskes/PLKB kantornya saja.
    - KANWIL : wajib `wilayah`, tanpa kantor; melihat seluruh pengajuan KC di Kanwilnya (hanya-baca).
    - PUSAT  : tanpa wilayah/kantor; melihat seluruh pengajuan nasional (hanya-baca).
    Pengguna login TANPA penugasan aktif tidak dapat membuka halaman aplikasi apa pun (gagal tertutup). Dikelola pemilik lewat
    `manage.py kelola_penugasan` (tidak ada UI). Administrator Monitoring tetap memakai izin eksplisit app monitoring.
    """

    class Peran(models.TextChoices):
        KC = "KC", "Kantor Cabang"
        KANWIL = "KANWIL", "Kantor Wilayah"
        PUSAT = "PUSAT", "Kantor Pusat (hanya-baca)"

    user = models.OneToOneField("accounts.User", on_delete=models.CASCADE, related_name="penugasan_akses")
    peran = models.CharField("peran", max_length=10, choices=Peran.choices)
    wilayah = models.ForeignKey("faskes.Wilayah", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    kantor = models.ForeignKey("faskes.KantorCabang", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    aktif = models.BooleanField("aktif", default=True)
    catatan = models.CharField("catatan", max_length=200, blank=True)
    dibuat_pada = models.DateTimeField("dibuat pada", auto_now_add=True)
    diubah_pada = models.DateTimeField("diubah pada", auto_now=True)

    class Meta:
        verbose_name = "penugasan akses"
        verbose_name_plural = "penugasan akses"
        constraints = [
            models.CheckConstraint(
                condition=(models.Q(peran="KC", kantor__isnull=False, wilayah__isnull=False)
                           | models.Q(peran="KANWIL", kantor__isnull=True, wilayah__isnull=False)
                           | models.Q(peran="PUSAT", kantor__isnull=True, wilayah__isnull=True)),
                name="penugasan_cakupan_sesuai_peran",
            ),
        ]

    def clean(self):
        from django.core.exceptions import ValidationError

        if self.peran == self.Peran.KC and self.kantor_id and self.wilayah_id and self.kantor.wilayah_id != self.wilayah_id:
            raise ValidationError("Kantor Cabang tidak berada pada Kanwil yang dipilih.")

    def __str__(self):
        return f"{self.user} - {self.get_peran_display()}"
