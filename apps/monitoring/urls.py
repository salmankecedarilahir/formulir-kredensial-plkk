"""URL monitoring. Awalan (default `bpjstkoklokem/`) dipasang di config/urls.py dari settings.MONITORING_URL_PREFIKS.

SEMUA view di sini wajib melewati `monitoring_wajib` (kecuali halaman masuk/keluar); apps/monitoring/tests/test_keamanan.py
menelusuri setiap pola URL di bawah awalan ini sehingga view baru yang lupa dilindungi akan menggagalkan test.
"""

from django.urls import path

from . import views

app_name = "monitoring"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("masuk/", views.masuk, name="masuk"),
    path("keluar/", views.keluar, name="keluar"),
    # Hapus Draft (soft delete) / Pulihkan: GET = konfirmasi, POST + CSRF = aksi; wajib izin monitoring.kelola_draft.
    path("draft/<str:sumber>/<str:objek_id>/hapus/", views.hapus_draft, name="draft_hapus"),
    path("draft/<str:sumber>/<str:objek_id>/pulihkan/", views.pulihkan_draft, name="draft_pulihkan"),
]
