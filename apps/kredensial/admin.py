from django.contrib import admin

from .models import AspekLegalitas, IdentitasPemilik, IdentitasPLKK, Kredensial


class IdentitasPLKKInline(admin.StackedInline):
    model = IdentitasPLKK
    can_delete = False
    max_num = 1
    extra = 0


class IdentitasPemilikInline(admin.StackedInline):
    model = IdentitasPemilik
    can_delete = False
    max_num = 1
    extra = 0


class AspekLegalitasInline(admin.StackedInline):
    """Hanya-baca: jawaban legalitas diubah lewat halaman Legalitas agar aturan dokumen
    (mis. izin kedaluwarsa tidak boleh Ya) tidak dapat dilewati."""

    model = AspekLegalitas
    can_delete = False
    max_num = 1
    extra = 0
    fields = [*AspekLegalitas.ITEM, "diperbarui_oleh", "updated_at"]
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Kredensial)
class KredensialAdmin(admin.ModelAdmin):
    """Kredensial dibuat lewat alur aplikasi (bukan dari admin) agar snapshot,
    cakupan rumah sakit, dan aturan periode/versi selalu diterapkan. Faskes,
    snapshot, periode, dan versi bersifat tetap setelah dibuat."""

    list_display = ["nama_faskes_snapshot", "kode_faskes_snapshot", "periode", "versi", "status", "created_at"]
    list_filter = ["status", "periode", "wilayah_snapshot"]
    search_fields = ["nama_faskes_snapshot", "kode_faskes_snapshot"]
    readonly_fields = [
        "faskes",
        "nama_faskes_snapshot",
        "kode_faskes_snapshot",
        "wilayah_snapshot",
        "periode",
        "versi",
        "dibuat_oleh",
        "created_at",
        "updated_at",
    ]
    inlines = [IdentitasPLKKInline, IdentitasPemilikInline, AspekLegalitasInline]

    def has_add_permission(self, request):
        return False
