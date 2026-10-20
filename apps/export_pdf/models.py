"""Dokumen akhir (Tahap 8): versi export PDF resmi + PDF bertanda tangan.

    ExportPDF          satu versi export (v1, v2, ...) per Kredensial: snapshot data & nilai FINAL saat
                       export, file PDF hasil overlay, hash file + hash template. APPEND-ONLY: export lama
                       tidak pernah diubah/ditimpa; export ulang setelah revisi = versi baru.
    PDFBertandaTangan  scan PDF yang ditandatangani manual untuk SATU versi export. APPEND-ONLY: mengganti
                       file = revisi baru (file lama dan metadata tetap); yang berlaku = revisi terakhir.

Status export (GENERATED / SIGNED_UPLOADED) diturunkan dari ada/tidaknya PDF bertanda tangan, bukan
kolom yang diubah, sehingga baris ExportPDF benar-benar tidak pernah di-UPDATE. Status Kredensial
mengikuti versi export TERBARU (kredensial.services.tetapkan_status_dokumen_akhir): belum bertanda tangan ->
"Menunggu PDF bertanda tangan", sudah bertanda tangan -> "Selesai"; keduanya tetap boleh diedit, dan edit data
yang tersimpan mengembalikan status ke IN_PROGRESS (kredensial.services.tandai_data_berubah; riwayat tidak disentuh).

File berada di storage privat (storage/generated_pdf/<uuid>.pdf, storage/signed_pdf/<uuid>.pdf) tanpa
URL publik; unduh hanya lewat view admin yang memeriksa kepemilikan kredensial + versi.
"""

from fractions import Fraction

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.documents.models import _AppendOnlyModel
from apps.documents.storage import penyimpanan_dokumen
from apps.kredensial.models import Kredensial
from apps.scoring import kredensial as aturan

SUBFOLDER_GENERATED = "generated_pdf"
SUBFOLDER_SIGNED = "signed_pdf"


class StatusExport(models.TextChoices):
    GENERATED = "GENERATED", "Menunggu PDF bertanda tangan"
    SIGNED_UPLOADED = "SIGNED_UPLOADED", "PDF bertanda tangan sudah diupload"


class KategoriKredensial(models.TextChoices):
    A = aturan.KATEGORI_A, "A"
    B = aturan.KATEGORI_B, "B"
    C = aturan.KATEGORI_C, "C"


class ExportPDF(_AppendOnlyModel):
    kredensial = models.ForeignKey(
        Kredensial, verbose_name="kredensial", on_delete=models.PROTECT, related_name="export_pdf"
    )
    versi = models.PositiveIntegerField("versi export")
    dibuat_oleh = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="dibuat oleh",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    dibuat_oleh_nama = models.CharField("dibuat oleh (username saat export)", max_length=150, blank=True)
    dibuat_pada = models.DateTimeField("dibuat pada", default=timezone.now)

    # Nilai FINAL saat export (disalin dari hasil Review Tahap 7; tidak dihitung ulang).
    nilai_a = models.PositiveSmallIntegerField("Nilai Aspek a")
    nilai_b = models.PositiveSmallIntegerField("Nilai Aspek b")
    nilai_c = models.PositiveSmallIntegerField("Nilai Aspek c")
    nilai_berbobot_a = models.PositiveSmallIntegerField("a x 4")
    nilai_berbobot_b = models.PositiveSmallIntegerField("b x 3")
    nilai_berbobot_c = models.PositiveSmallIntegerField("c x 2")
    total_nilai_akhir = models.PositiveSmallIntegerField("Total Nilai Akhir")
    nilai_maksimum = models.PositiveSmallIntegerField("pembagi", default=aturan.NILAI_MAKSIMUM)
    persentase_exact = models.CharField(
        "Nilai Kredensial eksak", max_length=32, help_text="Pecahan eksak (pembilang/penyebut), mis. 25500/319."
    )
    persentase_tampil = models.CharField("Nilai Kredensial (tampilan)", max_length=16, help_text="Mis. 79,94%.")
    kategori = models.CharField("kategori", max_length=1, choices=KategoriKredensial.choices)
    snapshot = models.JSONField("snapshot data final saat export")

    # File hasil export (overlay di atas template resmi).
    file = models.FileField("file PDF", max_length=255, storage=penyimpanan_dokumen, editable=False)
    nama_file = models.CharField("nama file (tampilan)", max_length=255)
    ukuran_byte = models.PositiveBigIntegerField("ukuran (byte)")
    sha256 = models.CharField("SHA-256 PDF hasil export", max_length=64)
    jumlah_halaman = models.PositiveSmallIntegerField("jumlah halaman")
    template_sha256 = models.CharField("SHA-256 template resmi", max_length=64)
    versi_mapping = models.CharField("versi mapping overlay", max_length=32)
    peringatan = models.JSONField("peringatan (mis. teks dipotong)", default=list, blank=True)


    class Meta:
        ordering = ["kredensial", "-versi"]
        verbose_name = "export PDF resmi"
        verbose_name_plural = "export PDF resmi"
        constraints = [
            models.UniqueConstraint(fields=["kredensial", "versi"], name="exportpdf_kredensial_versi_unik"),
            models.CheckConstraint(condition=models.Q(versi__gte=1), name="exportpdf_versi_positif"),
            models.CheckConstraint(condition=models.Q(kategori__in=KategoriKredensial.values), name="exportpdf_kategori_valid"),
            models.CheckConstraint(condition=models.Q(ukuran_byte__gt=0), name="exportpdf_ukuran_positif"),
            models.CheckConstraint(
                condition=models.Q(total_nilai_akhir__lte=models.F("nilai_maksimum")), name="exportpdf_total_maks"
            ),
        ]

    def __str__(self):
        return f"Export v{self.versi} - {self.kredensial}"

    @property
    def persentase_fraction(self):
        return Fraction(self.persentase_exact)

    @property
    def perlu_review(self):
        return bool(self.peringatan)

    @property
    def info_lampiran(self):
        """Ringkasan lampiran dokumen asli di file ini (snapshot["lampiran"]); None untuk export sebelum fitur lampiran."""
        return (self.snapshot or {}).get("lampiran")

    def pdf_bertanda_tangan_terakhir(self):
        """Revisi PDF bertanda tangan yang berlaku (terakhir), atau None. Memakai cache prefetch bila ada."""
        semua = list(self.pdf_bertanda_tangan.all())
        return max(semua, key=lambda d: d.revisi) if semua else None

    @property
    def status(self):
        return StatusExport.SIGNED_UPLOADED if self.pdf_bertanda_tangan_terakhir() else StatusExport.GENERATED

    def get_status_display(self):
        return self.status.label


class PDFBertandaTangan(_AppendOnlyModel):
    export = models.ForeignKey(
        ExportPDF, verbose_name="versi export", on_delete=models.PROTECT, related_name="pdf_bertanda_tangan"
    )
    revisi = models.PositiveIntegerField("revisi")
    menggantikan = models.OneToOneField(
        "self",
        verbose_name="menggantikan revisi",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="pengganti",
    )
    file = models.FileField("file PDF", max_length=255, storage=penyimpanan_dokumen, editable=False)
    nama_file_asli = models.CharField(
        "nama file asli", max_length=255, help_text="Hanya untuk tampilan; tidak dipakai sebagai nama file di disk."
    )
    ukuran_byte = models.PositiveBigIntegerField("ukuran (byte)")
    sha256 = models.CharField("SHA-256", max_length=64)
    jumlah_halaman = models.PositiveSmallIntegerField("jumlah halaman")
    jumlah_halaman_sesuai = models.BooleanField("jumlah halaman sama dengan PDF export")
    peringatan = models.JSONField("peringatan", default=list, blank=True)
    diupload_oleh = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="diupload oleh",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    diupload_oleh_nama = models.CharField("diupload oleh (username saat upload)", max_length=150, blank=True)
    diupload_pada = models.DateTimeField("diupload pada", default=timezone.now)


    class Meta:
        ordering = ["export", "-revisi"]
        verbose_name = "PDF bertanda tangan"
        verbose_name_plural = "PDF bertanda tangan"
        constraints = [
            models.UniqueConstraint(fields=["export", "revisi"], name="pdfttd_export_revisi_unik"),
            models.CheckConstraint(condition=models.Q(revisi__gte=1), name="pdfttd_revisi_positif"),
            models.CheckConstraint(condition=models.Q(ukuran_byte__gt=0), name="pdfttd_ukuran_positif"),
        ]

    def __str__(self):
        return f"PDF bertanda tangan r{self.revisi} - {self.export}"
