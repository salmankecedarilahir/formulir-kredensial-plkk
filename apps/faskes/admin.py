from django.contrib import admin, messages
from django.db.models import Count

from .models import Faskes, KantorCabang, ScopeRumahSakit, Wilayah


@admin.register(Wilayah)
class WilayahAdmin(admin.ModelAdmin):
    list_display = ["nama", "jumlah_faskes", "updated_at"]
    search_fields = ["nama"]

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_jumlah_faskes=Count("faskes"))

    @admin.display(description="jumlah faskes", ordering="_jumlah_faskes")
    def jumlah_faskes(self, obj):
        return obj._jumlah_faskes


@admin.register(KantorCabang)
class KantorCabangAdmin(admin.ModelAdmin):
    list_display = ["nama", "wilayah", "jumlah_faskes", "updated_at"]
    list_filter = ["wilayah"]
    list_select_related = ["wilayah"]
    search_fields = ["nama"]

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_jumlah_faskes=Count("faskes"))

    @admin.display(description="jumlah faskes", ordering="_jumlah_faskes")
    def jumlah_faskes(self, obj):
        return obj._jumlah_faskes


@admin.register(Faskes)
class FaskesAdmin(admin.ModelAdmin):
    list_display = ["kode_faskes", "nama_faskes", "wilayah", "kantor", "scope_rumah_sakit", "updated_at"]
    list_filter = ["scope_rumah_sakit", "wilayah"]
    list_select_related = ["wilayah", "kantor"]
    search_fields = ["kode_faskes", "nama_faskes"]
    readonly_fields = ["created_at", "updated_at"]
    actions = ["tandai_rumah_sakit", "tandai_bukan_rumah_sakit", "tandai_belum_diverifikasi"]

    def _tandai(self, request, queryset, scope):
        """Ubah klasifikasi massal dan catat tiap perubahan di log admin (siapa, kapan)."""
        berubah = list(queryset.exclude(scope_rumah_sakit=scope))
        label = ScopeRumahSakit(scope).label
        for faskes in berubah:
            lama = faskes.get_scope_rumah_sakit_display()
            faskes.scope_rumah_sakit = scope
            faskes.save(update_fields=["scope_rumah_sakit", "updated_at"])
            self.log_change(request, faskes, f'Cakupan rumah sakit: "{lama}" -> "{label}".')
        self.message_user(
            request,
            f'{len(berubah)} faskes ditandai "{label}" ({queryset.count() - len(berubah)} sudah berstatus sama).',
            messages.SUCCESS,
        )

    @admin.action(description="Tandai terpilih sebagai Rumah sakit")
    def tandai_rumah_sakit(self, request, queryset):
        self._tandai(request, queryset, ScopeRumahSakit.RUMAH_SAKIT)

    @admin.action(description="Tandai terpilih sebagai Bukan rumah sakit")
    def tandai_bukan_rumah_sakit(self, request, queryset):
        self._tandai(request, queryset, ScopeRumahSakit.NON_RUMAH_SAKIT)

    @admin.action(description="Kembalikan terpilih ke Belum diverifikasi")
    def tandai_belum_diverifikasi(self, request, queryset):
        self._tandai(request, queryset, ScopeRumahSakit.BELUM_DIVERIFIKASI)
