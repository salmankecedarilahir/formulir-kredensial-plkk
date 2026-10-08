"""Admin Aspek Sarana dan Prasarana: hanya-baca.

Jawaban hanya diubah lewat halaman Sarpras agar validasi, perhitungan nilai di server, dan
jejak audit (LogSarpras) selalu diterapkan. Histori tidak dapat dihapus.
"""

from django.contrib import admin

from .models import AspekSarpras, LogSarpras


class _HanyaBacaAdmin(admin.ModelAdmin):
    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(AspekSarpras)
class AspekSarprasAdmin(_HanyaBacaAdmin):
    list_display = ["kredensial", "nilai_aspek_b", "dinilai_pada", "diperbarui_oleh", "updated_at"]
    list_select_related = ["kredensial", "diperbarui_oleh"]
    readonly_fields = [
        "kredensial",
        *AspekSarpras.ITEM,
        "nilai_aspek_b",
        "rincian_nilai",
        "dinilai_pada",
        "dinilai_oleh",
        "diperbarui_oleh",
        "created_at",
        "updated_at",
    ]
    fields = readonly_fields


@admin.register(LogSarpras)
class LogSarprasAdmin(_HanyaBacaAdmin):
    list_display = ["pada", "aksi", "kredensial", "nilai_aspek_b", "oleh"]
    list_filter = ["aksi"]
    list_select_related = ["kredensial", "oleh"]
    readonly_fields = ["kredensial", "aksi", "perubahan", "nilai_aspek_b", "nilai_sebelumnya", "oleh", "pada"]
    fields = readonly_fields
