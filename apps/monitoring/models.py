import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone


class AksesMonitoring(models.Model):
    """Penanda izin saja, TANPA tabel (managed=False): wadah izin `monitoring.akses_monitoring`.

    Hanya akun yang diberi izin ini secara EKSPLISIT (langsung atau lewat grup) yang dapat membuka dashboard monitoring;
    superuser tanpa pemberian eksplisit pun tidak (lihat apps.monitoring.akses). Tidak ada izin add/change/delete/view
    bawaan karena tidak ada data yang dikelola lewat model ini.
    """

    class Meta:
        managed = False
        default_permissions = ()
        permissions = [("akses_monitoring", "Boleh membuka dashboard monitoring nasional (hanya-baca)")]


class PercobaanLoginMonitoring(models.Model):
    """Satu percobaan masuk ke dashboard monitoring, untuk pembatas percobaan LINTAS instance serverless.

    Disimpan di database (bukan memori proses). Tidak ada username, sandi, alamat IP mentah, maupun data kredensial:
    `kunci` = HMAC-SHA256 alamat klien dengan SECRET_KEY (apps.kredensial.pin.kunci_klien). Percobaan berhasil dihapus;
    baris lama dibersihkan otomatis (apps.monitoring.pembatas).
    """

    waktu = models.DateTimeField("waktu percobaan", db_index=True)
    kunci = models.CharField("kunci klien (HMAC)", max_length=64, db_index=True)

    class Meta:
        verbose_name = "percobaan login monitoring"
        verbose_name_plural = "percobaan login monitoring"

    def __str__(self):
        return f"Percobaan login monitoring {self.waktu:%Y-%m-%d %H:%M:%S}"


class DraftDihapus(models.Model):
    """SOFT DELETE draft oleh tim monitoring: baris penanda di tabel terpisah, BUKAN penghapusan data.

    Pengajuan, isian, lampiran (file di Blob), skor, status, nomor pengajuan, dan kepemilikan browser TIDAK diubah. Selama baris
    ini ada, pengajuan tidak tampil di daftar/statistik aktif (monitoring dan dashboard cabang) dan semua route penyuntingannya
    menjawab "draft dihapus" (apps.monitoring.draft.DraftDihapusMiddleware). Pulihkan = hapus baris ini.

    Tepat satu tujuan: Kredensial (RS, Pratama, Faskes Baru) ATAU KredensialPLKB. CASCADE: bila pengajuannya kelak dihapus permanen
    lewat jalur resmi lain, penandanya ikut hilang (jejak tetap ada di LogDraftMonitoring yang tidak memakai foreign key).
    """

    kredensial = models.OneToOneField("kredensial.Kredensial", on_delete=models.CASCADE, null=True, blank=True,
                                      related_name="penghapusan_monitoring")
    plkb = models.OneToOneField("plkb.KredensialPLKB", on_delete=models.CASCADE, null=True, blank=True,
                                related_name="penghapusan_monitoring")
    dihapus_pada = models.DateTimeField("dihapus pada", default=timezone.now)
    dihapus_oleh = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    alasan = models.CharField("alasan", max_length=200, blank=True)

    class Meta:
        verbose_name = "draft dihapus (monitoring)"
        verbose_name_plural = "draft dihapus (monitoring)"
        default_permissions = ()
        permissions = [("kelola_draft", "Boleh menghapus (soft delete) dan memulihkan draft dari dashboard monitoring")]
        constraints = [
            models.CheckConstraint(
                condition=Q(kredensial__isnull=False, plkb__isnull=True) | Q(kredensial__isnull=True, plkb__isnull=False),
                name="monitoring_draftdihapus_satu_tujuan",
            ),
        ]

    def __str__(self):
        return f"Draft dihapus {self.kredensial_id or self.plkb_id} ({self.dihapus_pada:%Y-%m-%d %H:%M})"


class LogDraftMonitoring(models.Model):
    """Jejak audit SETIAP hapus/pulihkan draft dari dashboard monitoring. Hanya ditambah, tidak pernah diubah oleh aplikasi.

    Sengaja TANPA foreign key ke pengajuan (snapshot teks + ID) agar jejak tetap utuh apa pun yang terjadi pada pengajuannya.
    Tidak memuat data pribadi isian/dokumen; `klien` = HMAC alamat klien (sama dengan pembatas login), bukan IP mentah.
    """

    HAPUS, PULIHKAN = "HAPUS", "PULIHKAN"
    PILIHAN_AKSI = [(HAPUS, "Hapus draft"), (PULIHKAN, "Pulihkan draft")]

    waktu = models.DateTimeField("waktu", default=timezone.now, db_index=True)
    aksi = models.CharField("aksi", max_length=10, choices=PILIHAN_AKSI)
    sumber = models.CharField("sumber", max_length=12)  # KREDENSIAL / PLKB
    objek_id = models.CharField("ID pengajuan", max_length=36, db_index=True)
    kategori = models.CharField("jenis", max_length=12)
    nama = models.CharField("nama faskes / PLKB", max_length=255)
    kode = models.CharField("kode faskes", max_length=64, blank=True)
    periode = models.PositiveSmallIntegerField("periode")
    nomor = models.PositiveSmallIntegerField("nomor pengajuan")
    status = models.CharField("status saat aksi", max_length=30)
    akun = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    akun_username = models.CharField("username", max_length=150)
    klien = models.CharField("kunci klien (HMAC)", max_length=64, blank=True)
    alasan = models.CharField("alasan", max_length=200, blank=True)

    class Meta:
        verbose_name = "log hapus/pulihkan draft monitoring"
        verbose_name_plural = "log hapus/pulihkan draft monitoring"
        default_permissions = ()
        ordering = ["-waktu", "-pk"]

    def __str__(self):
        return f"{self.aksi} {self.sumber} {self.objek_id} oleh {self.akun_username} ({self.waktu:%Y-%m-%d %H:%M})"


class EksporMonitoring(models.Model):
    """Inventaris privat sementara; tidak menyimpan isi formulir atau file."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    akun = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    sesi = models.CharField(max_length=64)  # HMAC terpisah, bukan session key
    waktu = models.DateTimeField()
    berakhir = models.DateTimeField(db_index=True)
    filter = models.JSONField()
    jumlah = models.PositiveIntegerField()

    class Meta:
        default_permissions = ()
        permissions = [("ekspor_nasional", "Boleh mengekspor formulir dan dokumen monitoring nasional")]


class BagianEksporMonitoring(models.Model):
    ekspor = models.ForeignKey(EksporMonitoring, on_delete=models.CASCADE, related_name="bagian")
    nomor = models.PositiveIntegerField()
    wilayah_id = models.PositiveIntegerField()
    jumlah = models.PositiveIntegerField()
    jumlah_file = models.PositiveIntegerField()
    byte_file = models.PositiveBigIntegerField()
    rencana = models.JSONField()

    class Meta:
        default_permissions = ()
        constraints = [models.UniqueConstraint(fields=["ekspor", "nomor"], name="monitoring_ekspor_bagian_unik")]


class SlotEksporMonitoring(models.Model):
    """Lease lintas proses: maksimal satu stream per akun dan satu pembentukan inventaris pada saat yang sama."""

    akun = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, primary_key=True, related_name="+")
    sampai = models.DateTimeField(default=timezone.now)
    klaim = models.UUIDField(null=True)

    class Meta:
        default_permissions = ()


class SlotGlobalEkspor(models.Model):
    """Dua slot stream nasional bersama semua instance, dengan lease yang dapat kedaluwarsa."""

    nomor = models.PositiveSmallIntegerField(primary_key=True)
    sampai = models.DateTimeField(default=timezone.now)
    klaim = models.UUIDField(null=True)

    class Meta:
        default_permissions = ()


class LogEksporMonitoring(models.Model):
    """Audit tanpa nama faskes, isi, storage key, atau kredensial (tetap ada setelah TTL inventaris)."""

    waktu = models.DateTimeField(default=timezone.now, db_index=True)
    akun_id = models.BigIntegerField()
    ekspor_id = models.UUIDField(db_index=True, null=True)
    aksi = models.CharField(max_length=20)
    hasil = models.CharField(max_length=24)
    rincian = models.JSONField(default=dict, blank=True)

    class Meta:
        default_permissions = ()


class KuotaAkunEkspor(models.Model):
    akun = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, primary_key=True, related_name="+")
    hingga = models.DateTimeField(default=timezone.now)
    request = models.PositiveIntegerField(default=0)
    byte = models.PositiveBigIntegerField(default=0)

    class Meta:
        default_permissions = ()


class KuotaInventarisEkspor(models.Model):
    ekspor = models.OneToOneField(EksporMonitoring, on_delete=models.CASCADE, primary_key=True, related_name="+")
    request = models.PositiveIntegerField(default=0)
    byte = models.PositiveBigIntegerField(default=0)

    class Meta:
        default_permissions = ()


class LogAutentikasi(models.Model):
    """Jejak audit SETIAP peristiwa autentikasi akun administrator (Monitoring Nasional dan pintu pemeliharaan).

    Ditambahkan pada audit keamanan 2026-11-25: sebelum ini sesi tidak menyimpan asal login sehingga pembobolan tidak dapat
    diatribusikan (log Vercel Hobby hanya ±1 jam). Hanya ditambah, tidak pernah diubah aplikasi; tidak ada penghapusan otomatis
    (retensi diputuskan pemilik, lihat docs/SECURITY-HARDENING.md).

    Tidak pernah disimpan: sandi, username yang diketik untuk akun yang TIDAK ada (bisa berupa sandi salah ketik), alamat IP mentah,
    teks User-Agent, maupun session key. `klien` = HMAC alamat klien (sama dengan pembatas), `agen` = SHA-256[:16] User-Agent,
    `sesi` = SHA-256[:16] session key baru (cocokkan dengan sesi aktif tanpa membuka session key).
    """

    MASUK_BERHASIL = "MASUK_BERHASIL"
    MASUK_GAGAL = "MASUK_GAGAL"
    DITOLAK_PEMBATAS_KLIEN = "DITOLAK_KLIEN"
    DITOLAK_PEMBATAS_AKUN = "DITOLAK_AKUN"
    KELUAR = "KELUAR"
    SESI_BERAKHIR = "SESI_BERAKHIR"
    PILIHAN_KEJADIAN = [
        (MASUK_BERHASIL, "Masuk berhasil"), (MASUK_GAGAL, "Masuk gagal"),
        (DITOLAK_PEMBATAS_KLIEN, "Ditolak pembatas klien"), (DITOLAK_PEMBATAS_AKUN, "Ditolak pembatas akun"),
        (KELUAR, "Keluar"), (SESI_BERAKHIR, "Sesi berakhir (batas diam/mutlak)"),
    ]
    PINTU_MONITORING = "MONITORING"
    PINTU_PEMELIHARAAN = "PEMELIHARAAN"

    waktu = models.DateTimeField("waktu", default=timezone.now, db_index=True)
    kejadian = models.CharField("kejadian", max_length=16, choices=PILIHAN_KEJADIAN)
    pintu = models.CharField("pintu masuk", max_length=12)
    akun = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    akun_username = models.CharField("username akun terdaftar", max_length=150, blank=True)
    klien = models.CharField("kunci klien (HMAC)", max_length=64, blank=True)
    agen = models.CharField("sidik User-Agent", max_length=16, blank=True)
    sesi = models.CharField("sidik sesi", max_length=16, blank=True)

    class Meta:
        verbose_name = "log autentikasi"
        verbose_name_plural = "log autentikasi"
        default_permissions = ()
        indexes = [models.Index(fields=["akun", "waktu"], name="monitoring_logauth_akun_waktu")]

    def __str__(self):
        return f"{self.waktu:%Y-%m-%d %H:%M:%S} {self.kejadian} {self.akun_username or '-'}"
