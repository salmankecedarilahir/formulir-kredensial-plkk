"""Admin Aspek SDM: hanya-baca.

Daftar dokter dan pilihan SDM hanya diubah lewat halaman SDM agar alur verifikasi dua
tahap, aturan nilai, dan jejak audit selalu diterapkan. Histori tidak dapat dihapus.
"""

from django.contrib import admin

from . import katalog
from .models import (
    AspekSDM,
    DokterRekapSIP,
    DokterTerverifikasi,
    KandidatDokter,
    LogDaftarDokter,
    VerifikasiDaftarDokter,
)


class _HanyaBacaAdmin(admin.ModelAdmin):
    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(DokterRekapSIP)
class DokterRekapSIPAdmin(_HanyaBacaAdmin):
    list_display = ["nama", "nomor_sip", "berlaku_sampai", "kategori", "spesialisasi", "sumber", "kredensial"]
    list_filter = ["sumber", "kategori"]
    search_fields = ["nama", "nomor_sip", "kredensial__nama_faskes_snapshot", "kredensial__kode_faskes_snapshot"]
    list_select_related = ["kredensial"]


@admin.register(AspekSDM)
class AspekSDMAdmin(_HanyaBacaAdmin):
    list_display = ["kredensial", "status_daftar_dokter", "nilai_aspek_a", "dinilai_pada", "updated_at"]
    list_select_related = ["kredensial"]
    readonly_fields = [
        "kredensial",
        *AspekSDM.ITEM,
        *katalog.FIELD_JUMLAH,
        "verifikasi_tahap_1",
        "daftar_final",
        "nilai_aspek_a",
        "rincian_nilai",
        "daftar_final_dinilai",
        "dinilai_pada",
        "dinilai_oleh",
        "diperbarui_oleh",
        "created_at",
        "updated_at",
    ]
    fields = readonly_fields


@admin.register(KandidatDokter)
class KandidatDokterAdmin(_HanyaBacaAdmin):
    list_display = ["nama", "kategori", "spesialisasi", "status_aktif", "status", "sumber", "kredensial", "dokumen"]
    list_filter = ["kategori", "status", "sumber", "diedit_manual"]
    search_fields = ["nama", "nama_ocr", "kredensial__nama_faskes_snapshot"]
    list_select_related = ["kredensial", "dokumen"]
    readonly_fields = [
        "kredensial",
        "dokumen",
        "hasil_ekstraksi",
        "nomor_baris",
        "teks_baris",
        "sumber",
        "nama_ocr",
        "kategori_saran",
        "spesialisasi_saran",
        "spesialisasi_lainnya_saran",
        "status_aktif_saran",
        "gelar_terdeteksi",
        "catatan_parser",
        "confidence",
        "nama",
        "kategori",
        "spesialisasi",
        "spesialisasi_lainnya",
        "status_aktif",
        "status",
        "digabung_ke",
        "dokumen_sip",
        "diedit_manual",
        "field_diubah",
        "dibuat_oleh",
        "diubah_oleh",
        "created_at",
        "updated_at",
    ]
    fields = readonly_fields


class DokterTerverifikasiInline(admin.TabularInline):
    model = DokterTerverifikasi
    extra = 0
    can_delete = False
    fields = ["nama", "nama_ocr", "kategori", "spesialisasi", "spesialisasi_lainnya", "status_aktif", "status_kandidat", "diedit_manual"]
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(VerifikasiDaftarDokter)
class VerifikasiDaftarDokterAdmin(_HanyaBacaAdmin):
    list_display = ["pk", "kredensial", "tahap", "diverifikasi_oleh", "diverifikasi_pada"]
    list_filter = ["tahap"]
    list_select_related = ["kredensial", "diverifikasi_oleh"]
    readonly_fields = ["kredensial", "tahap", "berdasarkan", "dokumen_sumber", "ringkasan", "diverifikasi_oleh", "diverifikasi_pada"]
    fields = readonly_fields
    inlines = [DokterTerverifikasiInline]


@admin.register(LogDaftarDokter)
class LogDaftarDokterAdmin(_HanyaBacaAdmin):
    list_display = ["pada", "aksi", "kredensial", "kandidat", "oleh"]
    list_filter = ["aksi"]
    list_select_related = ["kredensial", "kandidat", "oleh"]
    readonly_fields = ["kredensial", "aksi", "kandidat", "kandidat_lain", "dokumen", "verifikasi", "data", "oleh", "pada"]
    fields = readonly_fields
