from django.contrib import admin, messages
from django.db.models import Count

from .models import Faskes, KantorCabang, LogIzinKlasifikasi, LogKlasifikasiFaskes, ScopeRumahSakit, Wilayah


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
    list_display = ["kode_faskes", "nama_faskes", "wilayah", "kantor", "jenis_faskes", "scope_rumah_sakit", "sumber", "updated_at"]
    list_filter = ["sumber", "jenis_faskes", "scope_rumah_sakit", "wilayah"]
    list_select_related = ["wilayah", "kantor"]
    search_fields = ["kode_faskes", "nama_faskes"]
    # Jenis faskes hanya diubah lewat apps.faskes.klasifikasi (izin + alasan + log), tidak lewat form admin.
    readonly_fields = ["jenis_faskes", "sumber", "created_at", "updated_at"]
    actions = ["tandai_rumah_sakit", "tandai_bukan_rumah_sakit", "tandai_belum_diverifikasi"]

    def _tandai(self, request, queryset, scope):
        """Ubah klasifikasi massal dan catat tiap perubahan di log admin (siapa, kapan). Entri faskes baru dilewati."""
        queryset = queryset.master()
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


@admin.register(LogKlasifikasiFaskes)
class LogKlasifikasiFaskesAdmin(admin.ModelAdmin):
    """Hanya-baca: log append-only tidak dapat ditambah, diubah, atau dihapus lewat admin."""

    list_display = ["waktu", "kode_faskes", "nama_faskes", "jenis_sebelum", "jenis_sesudah", "aktor_username", "asal"]
    list_filter = ["jenis_sesudah", "asal"]
    search_fields = ["kode_faskes", "nama_faskes", "aktor_username"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(LogIzinKlasifikasi)
class LogIzinKlasifikasiAdmin(admin.ModelAdmin):
    """Hanya-baca: log append-only pemberian/pencabutan izin klasifikasi."""

    list_display = ["waktu", "aksi", "petugas_username", "persetujuan", "operator"]
    list_filter = ["aksi"]
    search_fields = ["petugas_username", "persetujuan", "operator"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
