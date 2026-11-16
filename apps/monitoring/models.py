from django.db import models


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
