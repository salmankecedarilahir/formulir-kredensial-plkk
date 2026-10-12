"""Admin dokumen akhir: hanya-baca (export dan PDF bertanda tangan bersifat append-only).

Export hanya dibuat lewat tombol Generate PDF Resmi (Review dihitung ulang server); upload PDF bertanda tangan
hanya lewat section Dokumen Akhir agar validasi file dan revisi selalu diterapkan. Field `file` tidak
ditampilkan karena storage tidak memiliki URL publik; unduh lewat tautan view admin.
"""

from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html

from apps.documents.admin import _HanyaBacaAdmin

from .models import ExportPDF, PDFBertandaTangan


@admin.register(ExportPDF)
class ExportPDFAdmin(_HanyaBacaAdmin):
    list_display = ["kredensial", "versi", "persentase_tampil", "kategori", "dibuat_oleh_nama", "dibuat_pada"]
    list_filter = ["kategori"]
    search_fields = ["kredensial__nama_faskes_snapshot", "kredensial__kode_faskes_snapshot", "sha256"]
    list_select_related = ["kredensial"]
    fields = [
        "kredensial",
        "versi",
        "tautan_file",
        "nama_file",
        "dibuat_oleh",
        "dibuat_oleh_nama",
        "dibuat_pada",
        "nilai_a",
        "nilai_b",
        "nilai_c",
        "nilai_berbobot_a",
        "nilai_berbobot_b",
        "nilai_berbobot_c",
        "total_nilai_akhir",
        "nilai_maksimum",
        "persentase_exact",
        "persentase_tampil",
        "kategori",
        "ukuran_byte",
        "sha256",
        "jumlah_halaman",
        "template_sha256",
        "versi_mapping",
        "peringatan",
        "snapshot",
    ]
    readonly_fields = fields

    @admin.display(description="file")
    def tautan_file(self, obj):
        return format_html('<a href="{}">Unduh</a>', reverse("export_pdf:unduh", args=[obj.kredensial_id, obj.versi]))


@admin.register(PDFBertandaTangan)
class PDFBertandaTanganAdmin(_HanyaBacaAdmin):
    list_display = ["export", "revisi", "nama_file_asli", "jumlah_halaman", "jumlah_halaman_sesuai", "diupload_oleh_nama", "diupload_pada"]
    list_filter = ["jumlah_halaman_sesuai"]
    search_fields = ["nama_file_asli", "sha256", "export__kredensial__nama_faskes_snapshot"]
    list_select_related = ["export__kredensial"]
    fields = [
        "export",
        "revisi",
        "menggantikan",
        "tautan_file",
        "nama_file_asli",
        "ukuran_byte",
        "sha256",
        "jumlah_halaman",
        "jumlah_halaman_sesuai",
        "peringatan",
        "diupload_oleh",
        "diupload_oleh_nama",
        "diupload_pada",
    ]
    readonly_fields = fields

    @admin.display(description="file")
    def tautan_file(self, obj):
        return format_html(
            '<a href="{}">Unduh</a>',
            reverse("export_pdf:unduh_ttd", args=[obj.export.kredensial_id, obj.export.versi, obj.revisi]),
        )
