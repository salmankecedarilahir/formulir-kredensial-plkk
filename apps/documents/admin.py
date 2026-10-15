"""Admin dokumen: hanya-baca.

Upload, ekstraksi, dan konfirmasi hanya lewat halaman Legalitas agar validasi
file, aturan masa berlaku, dan jejak audit selalu diterapkan. Histori tidak
dapat dihapus dari admin. File dibuka lewat view unduh (tanpa login; aplikasi demo);
field `file` sengaja tidak ditampilkan karena storage tidak memiliki URL publik.
"""

from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html

from .models import Dokumen, HasilEkstraksi, VerifikasiDokumen


class _HanyaBacaAdmin(admin.ModelAdmin):
    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Dokumen)
class DokumenAdmin(_HanyaBacaAdmin):
    list_display = [
        "nama_file_asli",
        "jenis",
        "kredensial",
        "is_current",
        "status_proses",
        "status_verifikasi",
        "diupload_pada",
    ]
    list_filter = ["jenis", "is_current", "status_proses", "status_verifikasi"]
    search_fields = ["nama_file_asli", "kredensial__nama_faskes_snapshot", "kredensial__kode_faskes_snapshot"]
    list_select_related = ["kredensial"]
    fields = [
        "kredensial",
        "jenis",
        "tautan_file",
        "nama_file_asli",
        "nama_file_internal",
        "tipe_file",
        "ukuran_byte",
        "sha256",
        "diupload_oleh",
        "diupload_pada",
        "status_proses",
        "status_verifikasi",
        "is_current",
        "menggantikan",
        "diganti_pada",
        "created_at",
        "updated_at",
    ]
    readonly_fields = fields

    @admin.display(description="file")
    def tautan_file(self, obj):
        url = reverse("documents:unduh", args=[obj.kredensial_id, obj.pk])
        return format_html('<a href="{}" target="_blank" rel="noopener">Buka file</a>', url)

    @admin.display(description="nama file di storage")
    def nama_file_internal(self, obj):
        return obj.file.name


@admin.register(HasilEkstraksi)
class HasilEkstraksiAdmin(_HanyaBacaAdmin):
    list_display = ["pk", "dokumen", "status", "metode", "engine", "confidence", "created_at"]
    list_filter = ["status", "metode"]
    list_select_related = ["dokumen"]
    readonly_fields = [
        "dokumen",
        "status",
        "metode",
        "engine",
        "confidence",
        "jumlah_halaman",
        "parser",
        "field_terparsing",
        "pesan",
        "durasi_ms",
        "teks_mentah",
        "created_at",
    ]
    fields = readonly_fields


@admin.register(VerifikasiDokumen)
class VerifikasiDokumenAdmin(_HanyaBacaAdmin):
    list_display = ["pk", "dokumen", "tanggal_berakhir", "berbeda_dari_ekstraksi", "diverifikasi_oleh", "diverifikasi_pada"]
    list_filter = ["berbeda_dari_ekstraksi"]
    list_select_related = ["dokumen", "diverifikasi_oleh"]
    readonly_fields = [
        "dokumen",
        "hasil_ekstraksi",
        "nomor",
        "nama_dokter",
        "tanggal_terbit",
        "tanggal_mulai_berlaku",
        "tanggal_berakhir",
        "nilai_ekstraksi",
        "nilai_info_durasi",
        "field_dikoreksi",
        "berbeda_dari_ekstraksi",
        "diverifikasi_oleh",
        "diverifikasi_pada",
    ]
    fields = readonly_fields
