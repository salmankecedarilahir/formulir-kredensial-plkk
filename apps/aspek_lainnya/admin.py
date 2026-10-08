"""Admin Aspek Lainnya: hanya-baca.

Jawaban hanya diubah lewat halaman Aspek Lainnya agar validasi, perhitungan nilai di server, dan
jejak audit (LogAspekLainnya) selalu diterapkan. Histori tidak dapat dihapus.
"""

from django.contrib import admin

from apps.sarpras.admin import _HanyaBacaAdmin

from .models import AspekLainnya, LogAspekLainnya


@admin.register(AspekLainnya)
class AspekLainnyaAdmin(_HanyaBacaAdmin):
    list_display = ["kredensial", "nilai_aspek_c", "dinilai_pada", "diperbarui_oleh", "updated_at"]
    list_select_related = ["kredensial", "diperbarui_oleh"]
    readonly_fields = [
        "kredensial",
        *AspekLainnya.ITEM,
        "nilai_aspek_c",
        "rincian_nilai",
        "dinilai_pada",
        "dinilai_oleh",
        "diperbarui_oleh",
        "created_at",
        "updated_at",
    ]
    fields = readonly_fields


@admin.register(LogAspekLainnya)
class LogAspekLainnyaAdmin(_HanyaBacaAdmin):
    list_display = ["pada", "aksi", "kredensial", "nilai_aspek_c", "oleh"]
    list_filter = ["aksi"]
    list_select_related = ["kredensial", "oleh"]
    readonly_fields = ["kredensial", "aksi", "perubahan", "nilai_aspek_c", "nilai_sebelumnya", "oleh", "pada"]
    fields = readonly_fields
