"""Dokumen kredensial (Tahap 3: dokumen Aspek Legalitas).

Tiga lapis data yang sengaja dipisah:

  Dokumen            file + metadata upload + status proses & verifikasi + penanda current
  HasilEkstraksi     keluaran mesin (teks mentah, metode, confidence, field hasil parser);
                     append-only (save/update/bulk_update/delete ditolak oleh AppendOnlyQuerySet
                     dan _AppendOnlyModel), tidak pernah diubah walau admin mengoreksi
  VerifikasiDokumen  data yang dikonfirmasi admin (VERIFIED DATA); append-only, setiap
                     konfirmasi ulang menjadi baris baru sehingga histori koreksi utuh

Upload ulang membuat baris Dokumen baru (file lama tetap ada, `is_current=False`).
File biner tidak pernah masuk database; yang disimpan hanya nama file internal.
"""

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedModel
from apps.kredensial.models import Kredensial

from .masa_berlaku import StatusBerlaku, status_berlaku
from .storage import penyimpanan_dokumen


class JenisDokumen(models.TextChoices):
    IZIN_OPERASIONAL = "IZIN_OPERASIONAL", "Surat Izin Operasional"
    SIP = "SIP", "Surat Izin Praktik (SIP)"
    # Tahap 4 (Aspek SDM): satu kredensial boleh memiliki beberapa file daftar dokter current.
    DAFTAR_DOKTER_AKTIF = "DAFTAR_DOKTER_AKTIF", "Daftar Dokter Aktif"
    # Aspek SDM (input jumlah): SATU dokumen rekap berisi nama dokter + nomor SIP, bukan SIP per dokter.
    REKAP_SIP_DOKTER = "REKAP_SIP_DOKTER", "Rekap SIP Dokter"
    # Bukti jawaban "Ya" (upload saja, tanpa OCR/verifikasi field; dilampirkan pada PDF export).
    NPWP = "NPWP", "Nomor Pokok Wajib Pajak (NPWP)"
    BPJS_KETENAGAKERJAAN = "BPJS_KETENAGAKERJAAN", "Sertifikat Kepesertaan BPJS Ketenagakerjaan"
    # Lampiran bukti Legalitas RS butir 6 (jenis RS umum/khusus) saat dijawab "Ya": upload saja, tanpa OCR.
    PANDUAN_PRAKTIK_KLINIS = "PANDUAN_PRAKTIK_KLINIS", "Panduan Praktik Klinis"
    SERTIFIKAT_HIPERKES = "SERTIFIKAT_HIPERKES", "Sertifikat Hiperkes"
    SERTIFIKAT_AK3 = "SERTIFIKAT_AK3", "Sertifikat Ahli K3 (AK3)"
    SERTIFIKAT_ACLS = "SERTIFIKAT_ACLS", "Sertifikat ACLS"
    SERTIFIKAT_ATLS = "SERTIFIKAT_ATLS", "Sertifikat ATLS"
    SERTIFIKAT_BTLS = "SERTIFIKAT_BTLS", "Sertifikat BTLS"


# Jenis dokumen yang dikelola halaman Aspek Legalitas (upload/koreksi/konfirmasi field).
JENIS_LEGALITAS = (JenisDokumen.IZIN_OPERASIONAL, JenisDokumen.SIP)

# Bukti jawaban "Ya": satu file per jenis, tanpa OCR. Legalitas (NPWP, BPJS) dan sertifikasi SDM.
JENIS_BUKTI_LEGALITAS = (JenisDokumen.NPWP, JenisDokumen.BPJS_KETENAGAKERJAAN)
# Lampiran legalitas RS yang TIDAK menjadi syarat jawaban "Ya" (opsional) dan hanya ada pada Formulir RS.
JENIS_LAMPIRAN_LEGALITAS = (JenisDokumen.PANDUAN_PRAKTIK_KLINIS,)
JENIS_BUKTI_SERTIFIKASI = (
    JenisDokumen.SERTIFIKAT_HIPERKES,
    JenisDokumen.SERTIFIKAT_AK3,
    JenisDokumen.SERTIFIKAT_ACLS,
    JenisDokumen.SERTIFIKAT_ATLS,
    JenisDokumen.SERTIFIKAT_BTLS,
)
JENIS_BUKTI = (*JENIS_BUKTI_LEGALITAS, *JENIS_LAMPIRAN_LEGALITAS, *JENIS_BUKTI_SERTIFIKASI)
# Slug URL upload bukti (/legalitas/dokumen/bukti/<slug>/upload/) dan anchor halaman (#bukti-<slug>).
SLUG_BUKTI = {
    JenisDokumen.NPWP: "npwp",
    JenisDokumen.BPJS_KETENAGAKERJAAN: "bpjs-ketenagakerjaan",
    JenisDokumen.PANDUAN_PRAKTIK_KLINIS: "panduan-praktik-klinis",
    JenisDokumen.SERTIFIKAT_HIPERKES: "hiperkes",
    JenisDokumen.SERTIFIKAT_AK3: "ak3",
    JenisDokumen.SERTIFIKAT_ACLS: "acls",
    JenisDokumen.SERTIFIKAT_ATLS: "atls",
    JenisDokumen.SERTIFIKAT_BTLS: "btls",
}

# Jenis yang hanya boleh punya SATU dokumen current: upload baru menggantikan yang lama (file lama tetap disimpan).
JENIS_SATU_CURRENT = (JenisDokumen.IZIN_OPERASIONAL, JenisDokumen.REKAP_SIP_DOKTER, *JENIS_BUKTI)

# Subfolder storage per jenis (sesuai struktur storage/ di README).
SUBFOLDER_JENIS = {
    JenisDokumen.IZIN_OPERASIONAL: "legalitas/izin_operasional",
    JenisDokumen.SIP: "legalitas/sip",
    JenisDokumen.DAFTAR_DOKTER_AKTIF: "daftar_dokter",
    JenisDokumen.REKAP_SIP_DOKTER: "rekap_sip_dokter",
    JenisDokumen.NPWP: "legalitas/npwp",
    JenisDokumen.BPJS_KETENAGAKERJAAN: "legalitas/bpjs_ketenagakerjaan",
    JenisDokumen.PANDUAN_PRAKTIK_KLINIS: "legalitas/panduan_praktik_klinis",
    JenisDokumen.SERTIFIKAT_HIPERKES: "sertifikasi/hiperkes",
    JenisDokumen.SERTIFIKAT_AK3: "sertifikasi/ak3",
    JenisDokumen.SERTIFIKAT_ACLS: "sertifikasi/acls",
    JenisDokumen.SERTIFIKAT_ATLS: "sertifikasi/atls",
    JenisDokumen.SERTIFIKAT_BTLS: "sertifikasi/btls",
}


class TipeFile(models.TextChoices):
    """Tipe file hasil deteksi isi (signature), bukan dari nama file/content-type browser."""

    PDF = "PDF", "PDF"
    JPEG = "JPEG", "JPEG"
    PNG = "PNG", "PNG"
    # Hanya untuk Rekap SIP Dokter (tabel Excel): dibaca menjadi baris rekap, tidak di-OCR dan tidak digabung ke PDF.
    XLSX = "XLSX", "Excel (XLSX)"


MIME_TIPE_FILE = {
    TipeFile.PDF: "application/pdf",
    TipeFile.JPEG: "image/jpeg",
    TipeFile.PNG: "image/png",
    TipeFile.XLSX: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
EKSTENSI_TIPE_FILE = {TipeFile.PDF: "pdf", TipeFile.JPEG: "jpg", TipeFile.PNG: "png", TipeFile.XLSX: "xlsx"}


class StatusProses(models.TextChoices):
    """Tahap ekstraksi teks (mesin)."""

    UPLOADED = "UPLOADED", "Terunggah, belum diproses"
    PROCESSING = "PROCESSING", "Sedang diproses"
    EXTRACTED = "EXTRACTED", "Ekstraksi selesai"
    FAILED = "FAILED", "Ekstraksi gagal"


class StatusVerifikasi(models.TextChoices):
    """Tahap review admin. Hanya VERIFIED yang dapat menjadi dasar jawaban YA."""

    NEEDS_REVIEW = "NEEDS_REVIEW", "Perlu review admin"
    VERIFIED = "VERIFIED", "Terverifikasi"


class StatusDokumen(models.TextChoices):
    """Status gabungan untuk tampilan (dihitung, tidak disimpan).

    EXPIRED sengaja tidak disimpan: bergantung pada tanggal hari ini.
    """

    UPLOADED = "UPLOADED", "Terunggah"
    PROCESSING = "PROCESSING", "Sedang diproses"
    NEEDS_REVIEW = "NEEDS_REVIEW", "Perlu review admin"
    FAILED = "FAILED", "Ekstraksi gagal - isi manual"
    VERIFIED = "VERIFIED", "Terverifikasi"
    EXPIRED = "EXPIRED", "Kedaluwarsa"


class MetodeEkstraksi(models.TextChoices):
    TEXT_LAYER_PDF = "TEXT_LAYER_PDF", "Teks digital PDF (tanpa OCR)"
    OCR_LOKAL = "OCR_LOKAL", "OCR lokal"
    TIDAK_ADA = "TIDAK_ADA", "Tidak ada (ekstraksi gagal)"


class StatusEkstraksi(models.TextChoices):
    BERHASIL = "BERHASIL", "Berhasil"
    GAGAL = "GAGAL", "Gagal"


# Field data per jenis dokumen legalitas (nama sama pada keluaran parser dan VerifikasiDokumen).
# Daftar dokter dan Rekap SIP Dokter tidak memakai VerifikasiDokumen (alur lama: bertahap di apps/sdm; Rekap: tanpa verifikasi).
FIELD_DATA = {
    JenisDokumen.IZIN_OPERASIONAL: ("nomor", "tanggal_terbit", "tanggal_mulai_berlaku", "tanggal_berakhir"),
    JenisDokumen.SIP: ("nama_dokter", "nomor", "tanggal_terbit", "tanggal_berakhir"),
}


def _terakhir(manager):
    """Baris dengan pk terbesar; memakai cache prefetch_related bila ada."""
    baris = list(manager.all())
    return max(baris, key=lambda obj: obj.pk) if baris else None


class Dokumen(TimeStampedModel):
    kredensial = models.ForeignKey(
        Kredensial,
        verbose_name="kredensial",
        # Histori dokumen tidak boleh hilang bersama kredensial secara tidak sengaja.
        on_delete=models.PROTECT,
        related_name="dokumen",
    )
    jenis = models.CharField("jenis dokumen", max_length=30, choices=JenisDokumen.choices)
    file = models.FileField("file", max_length=255, storage=penyimpanan_dokumen, editable=False)
    nama_file_asli = models.CharField(
        "nama file asli", max_length=255, help_text="Hanya untuk tampilan; tidak dipakai sebagai nama file di disk."
    )
    tipe_file = models.CharField("tipe file", max_length=10, choices=TipeFile.choices)
    ukuran_byte = models.PositiveBigIntegerField("ukuran (byte)")
    sha256 = models.CharField("SHA-256", max_length=64)
    diupload_oleh = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="diupload oleh",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    diupload_pada = models.DateTimeField("diupload pada", default=timezone.now)
    status_proses = models.CharField(
        "status proses", max_length=20, choices=StatusProses.choices, default=StatusProses.UPLOADED
    )
    status_verifikasi = models.CharField(
        "status verifikasi", max_length=20, choices=StatusVerifikasi.choices, default=StatusVerifikasi.NEEDS_REVIEW
    )
    is_current = models.BooleanField(
        "dokumen aktif (current)",
        default=True,
        help_text="False bila sudah digantikan upload ulang; file dan datanya tetap disimpan sebagai histori.",
    )
    menggantikan = models.ForeignKey(
        "self",
        verbose_name="menggantikan dokumen",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="pengganti",
    )
    diganti_pada = models.DateTimeField("digantikan pada", null=True, blank=True)

    class Meta:
        ordering = ["-diupload_pada", "-pk"]
        verbose_name = "dokumen"
        verbose_name_plural = "dokumen"
        indexes = [models.Index(fields=["kredensial", "jenis", "is_current"], name="dokumen_kred_jenis_current")]
        constraints = [
            # Satu kredensial hanya punya satu Izin Operasional current (SIP boleh banyak: per dokter).
            models.UniqueConstraint(
                fields=["kredensial"],
                condition=models.Q(jenis=JenisDokumen.IZIN_OPERASIONAL, is_current=True),
                name="dokumen_izin_current_unik",
            ),
            models.UniqueConstraint(
                fields=["kredensial"],
                condition=models.Q(jenis=JenisDokumen.REKAP_SIP_DOKTER, is_current=True),
                name="dokumen_rekap_sip_current_unik",
            ),
            models.UniqueConstraint(
                fields=["kredensial", "jenis"],
                condition=models.Q(jenis__in=JENIS_BUKTI, is_current=True),
                name="dokumen_bukti_current_unik",
            ),
            models.CheckConstraint(condition=models.Q(jenis__in=JenisDokumen.values), name="dokumen_jenis_valid"),
            models.CheckConstraint(condition=models.Q(tipe_file__in=TipeFile.values), name="dokumen_tipe_valid"),
            models.CheckConstraint(
                condition=models.Q(status_proses__in=StatusProses.values), name="dokumen_status_proses_valid"
            ),
            models.CheckConstraint(
                condition=models.Q(status_verifikasi__in=StatusVerifikasi.values),
                name="dokumen_status_verifikasi_valid",
            ),
            models.CheckConstraint(condition=models.Q(ukuran_byte__gt=0), name="dokumen_ukuran_positif"),
        ]

    def __str__(self):
        return f"{self.get_jenis_display()} - {self.nama_file_asli} ({self.kredensial})"

    @property
    def content_type(self):
        return MIME_TIPE_FILE[self.tipe_file]

    @property
    def ekstraksi_terakhir(self):
        return _terakhir(self.hasil_ekstraksi)

    @property
    def ekstraksi_berhasil_terakhir(self):
        """Hasil ekstraksi berhasil terakhir: sumber nilai awal form koreksi dan pembanding verifikasi."""
        berhasil = [h for h in self.hasil_ekstraksi.all() if h.status == StatusEkstraksi.BERHASIL]
        return max(berhasil, key=lambda h: h.pk) if berhasil else None

    @property
    def verifikasi_terakhir(self):
        """Data terverifikasi yang berlaku (konfirmasi terakhir admin), atau None."""
        if self.status_verifikasi != StatusVerifikasi.VERIFIED:
            return None
        return _terakhir(self.verifikasi)

    @property
    def terverifikasi(self):
        return self.verifikasi_terakhir is not None

    def status_berlaku(self, tanggal_acuan=None):
        data = self.verifikasi_terakhir
        if data is None:
            return StatusBerlaku.BELUM_DIPASTIKAN
        return status_berlaku(data.tanggal_berakhir, terverifikasi=True, tanggal_acuan=tanggal_acuan)

    def status_dokumen(self, tanggal_acuan=None):
        """Status gabungan: UPLOADED / PROCESSING / NEEDS_REVIEW / FAILED / VERIFIED / EXPIRED.

        Dokumen terverifikasi yang masa berlakunya belum dapat dipastikan (tanpa tanggal
        berakhir; hanya mungkin pada data lama) tetap NEEDS_REVIEW.
        """
        if self.terverifikasi:
            berlaku = self.status_berlaku(tanggal_acuan)
            if berlaku == StatusBerlaku.EXPIRED:
                return StatusDokumen.EXPIRED
            if berlaku == StatusBerlaku.BERLAKU:
                return StatusDokumen.VERIFIED
            return StatusDokumen.NEEDS_REVIEW
        if self.status_proses == StatusProses.UPLOADED:
            return StatusDokumen.UPLOADED
        if self.status_proses == StatusProses.PROCESSING:
            return StatusDokumen.PROCESSING
        if self.status_proses == StatusProses.FAILED:
            return StatusDokumen.FAILED
        return StatusDokumen.NEEDS_REVIEW


class AppendOnlyError(ValueError):
    """Operasi ubah/hapus pada data jejak audit (append-only) ditolak."""


def _tolak(model, aksi):
    raise AppendOnlyError(
        f"{model._meta.verbose_name} bersifat append-only: {aksi} tidak diizinkan. "
        "Koreksi disimpan sebagai baris baru (mis. VerifikasiDokumen), riwayat tidak diubah atau dihapus."
    )


class AppendOnlyQuerySet(models.QuerySet):
    """QuerySet yang menutup jalur ubah/hapus massal dari application layer.

    Hanya membaca dan membuat baris baru (`create`, `get_or_create`, `bulk_create`)
    yang diizinkan. `update`, `bulk_update`, upsert, dan `delete` ditolak.
    Catatan: penghapusan berantai dari induknya (CASCADE saat Dokumen/Kredensial
    dihapus) tidak melewati QuerySet.delete(); jalur itu tidak tersedia di UI/admin
    (admin dokumen hanya-baca dan Django menolak menghapus kredensial yang memiliki dokumen).
    """

    def update(self, **kwargs):
        _tolak(self.model, "update massal")

    def bulk_update(self, objs, fields, batch_size=None):
        _tolak(self.model, "bulk_update")

    def update_or_create(self, defaults=None, create_defaults=None, **kwargs):
        _tolak(self.model, "update_or_create")

    def delete(self):
        _tolak(self.model, "hapus")

    def bulk_create(self, objs, *args, update_conflicts=False, **kwargs):
        if update_conflicts:
            _tolak(self.model, "bulk_create dengan update_conflicts (upsert)")
        return super().bulk_create(objs, *args, update_conflicts=False, **kwargs)


class _AppendOnlyModel(TimeStampedModel):
    """Baris yang hanya boleh dibuat, tidak pernah diubah atau dihapus langsung (jejak audit)."""

    objects = AppendOnlyQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args, force_insert=False, **kwargs):
        if not self._state.adding:
            _tolak(self, "ubah")
        # Selalu INSERT: instance baru dengan pk milik baris yang sudah ada tidak boleh
        # berubah menjadi UPDATE (menimpa baris lama); yang terjadi adalah IntegrityError.
        super().save(*args, force_insert=True, **kwargs)

    def delete(self, *args, **kwargs):
        _tolak(self, "hapus")


class HasilEkstraksi(_AppendOnlyModel):
    """Keluaran mentah ekstraksi teks/OCR untuk satu dokumen (satu baris per percobaan).

    Tidak pernah diedit: koreksi admin disimpan di VerifikasiDokumen. Teks mentah
    hanya ditampilkan ke admin terautentikasi dan tidak pernah ditulis ke log.
    """

    dokumen = models.ForeignKey(
        Dokumen, verbose_name="dokumen", on_delete=models.CASCADE, related_name="hasil_ekstraksi"
    )
    status = models.CharField("status", max_length=10, choices=StatusEkstraksi.choices)
    metode = models.CharField("metode ekstraksi", max_length=20, choices=MetodeEkstraksi.choices)
    engine = models.CharField("engine", max_length=100, blank=True, help_text="Nama dan versi engine lokal.")
    teks_mentah = models.TextField("teks mentah", blank=True)
    confidence = models.FloatField("confidence (0-100)", null=True, blank=True)
    jumlah_halaman = models.PositiveIntegerField("jumlah halaman diproses", null=True, blank=True)
    parser = models.CharField("parser", max_length=50, blank=True)
    field_terparsing = models.JSONField("field hasil parser", default=dict, blank=True)
    pesan = models.TextField("pesan", blank=True, help_text="Alasan gagal / petunjuk setup (tanpa isi dokumen).")
    durasi_ms = models.PositiveIntegerField("durasi (ms)", null=True, blank=True)

    class Meta:
        ordering = ["-pk"]
        verbose_name = "hasil ekstraksi"
        verbose_name_plural = "hasil ekstraksi"
        constraints = [
            models.CheckConstraint(condition=models.Q(status__in=StatusEkstraksi.values), name="ekstraksi_status_valid"),
            models.CheckConstraint(condition=models.Q(metode__in=MetodeEkstraksi.values), name="ekstraksi_metode_valid"),
        ]

    def __str__(self):
        return f"Ekstraksi #{self.pk} {self.get_status_display()} - dokumen {self.dokumen_id}"


class VerifikasiDokumen(_AppendOnlyModel):
    """Data dokumen yang sudah dikoreksi dan dikonfirmasi admin (VERIFIED DATA).

    Satu baris per konfirmasi; yang berlaku adalah baris terakhir. Tiga lapis nilai
    dipisah jelas:

      nilai_ekstraksi    salinan nilai yang ditemukan parser di teks OCR (pembanding)
      nilai_info_durasi  salinan informasi durasi yang terdeteksi saat konfirmasi (tanggal dasar
                         + durasi, mis. "5 tahun"); hanya informasi, TIDAK pernah dihitung menjadi
                         tanggal dan tidak dipakai aturan
      field model        nilai FINAL yang diketik/dikonfirmasi admin; satu-satunya yang dipakai
                         aturan kedaluwarsa

    `field_dikoreksi` mencatat field yang nilainya berbeda dari hasil OCR. Tanggal
    berakhir wajib diisi admin (Izin Operasional maupun SIP): dokumen tanpa tanggal
    berakhir yang dapat dipastikan tidak pernah dianggap berlaku.

    Integrasi Tahap SDM (belum dibuat): SIP kelak dikaitkan ke dokter hasil OCR
    daftar dokter melalui FK nullable baru (mis. `Dokumen.dokter`); `nama_dokter`
    terverifikasi di sini dapat menjadi kunci pencocokan awal.
    """

    dokumen = models.ForeignKey(Dokumen, verbose_name="dokumen", on_delete=models.CASCADE, related_name="verifikasi")
    hasil_ekstraksi = models.ForeignKey(
        HasilEkstraksi,
        verbose_name="hasil ekstraksi yang dibandingkan",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )
    nomor = models.CharField("nomor", max_length=150, blank=True)
    nama_dokter = models.CharField("nama dokter", max_length=150, blank=True)
    tanggal_terbit = models.DateField("tanggal terbit", null=True, blank=True)
    tanggal_mulai_berlaku = models.DateField("tanggal mulai berlaku", null=True, blank=True)
    tanggal_berakhir = models.DateField("tanggal berakhir / berlaku sampai", null=True, blank=True)
    nilai_ekstraksi = models.JSONField("nilai hasil OCR saat konfirmasi", default=dict, blank=True)
    nilai_info_durasi = models.JSONField("informasi durasi terdeteksi saat konfirmasi", default=dict, blank=True)
    field_dikoreksi = models.JSONField("field yang dikoreksi admin", default=list, blank=True)
    berbeda_dari_ekstraksi = models.BooleanField("berbeda dari hasil OCR", default=False)
    diverifikasi_oleh = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="diverifikasi oleh",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    diverifikasi_pada = models.DateTimeField("diverifikasi pada", default=timezone.now)

    class Meta:
        ordering = ["-pk"]
        verbose_name = "verifikasi dokumen"
        verbose_name_plural = "verifikasi dokumen"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(tanggal_mulai_berlaku__isnull=True)
                | models.Q(tanggal_berakhir__isnull=True)
                | models.Q(tanggal_mulai_berlaku__lte=models.F("tanggal_berakhir")),
                name="verifikasi_mulai_sebelum_berakhir",
            ),
        ]

    def __str__(self):
        return f"Verifikasi #{self.pk} - dokumen {self.dokumen_id}"
