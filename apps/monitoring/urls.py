"""URL monitoring. Awalan (default `bpjstkoklokem/`) dipasang di config/urls.py dari settings.MONITORING_URL_PREFIKS.

SEMUA view di sini wajib melewati `monitoring_wajib` (kecuali halaman masuk/keluar); apps/monitoring/tests/test_keamanan.py
menelusuri setiap pola URL di bawah awalan ini sehingga view baru yang lupa dilindungi akan menggagalkan test.
"""

from django.urls import path

from . import ekspor_views, views

app_name = "monitoring"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("masuk/", views.masuk, name="masuk"),
    path("keluar/", views.keluar, name="keluar"),
    path("ekspor/", ekspor_views.halaman, name="ekspor"),
    path("download-semua-formulir/", ekspor_views.halaman_semua, name="ekspor_semua"),
    path("download-semua-formulir/mulai/", ekspor_views.mulai, {"semua": True}, name="ekspor_semua_mulai"),
    path("ekspor/mulai/", ekspor_views.mulai, name="ekspor_mulai"),
    path("ekspor/data/", ekspor_views.data, name="ekspor_data"),
    path("ekspor/lapor/", ekspor_views.lapor, name="ekspor_lapor"),
    # Monitoring bertingkat (hanya-baca): Nasional -> Kanwil -> Kantor Cabang -> daftar pengajuan.
    path("kanwil/<int:wilayah_id>/", views.kanwil, name="kanwil"),
    path("kanwil/<int:wilayah_id>/cabang/<int:kantor_id>/", views.cabang, name="cabang"),
    path("kanwil/<int:wilayah_id>/belum-terpetakan/", views.cabang, name="cabang_belum_terpetakan"),
    # Hapus Draft (soft delete) / Pulihkan: GET = konfirmasi, POST + CSRF = aksi; wajib izin monitoring.kelola_draft.
    path("draft/<str:sumber>/<str:objek_id>/hapus/", views.hapus_draft, name="draft_hapus"),
    path("draft/<str:sumber>/<str:objek_id>/pulihkan/", views.pulihkan_draft, name="draft_pulihkan"),
]
