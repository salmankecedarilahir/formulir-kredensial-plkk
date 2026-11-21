"""URL utama project.

Catatan: folder storage/ (MEDIA_ROOT) sengaja tidak disajikan lewat URL publik
karena berisi dokumen kredensial. Unduhan dokumen hanya lewat view
documents:unduh dan export_pdf:unduh / export_pdf:unduh_ttd (tanpa login: aplikasi demo tanpa
autentikasi) yang memeriksa kepemilikan kredensial (dan versi export).
"""

from django.conf import settings
from django.urls import include, path

from apps.core import pemeliharaan

# /admin/ SENGAJA tidak dipasang: aplikasi demo tanpa halaman login apa pun. django.contrib.admin/auth tetap
# terpasang sebagai framework internal (model User, ModelAdmin diuji lewat apps/core/tests/urls_admin.py).

urlpatterns = [
    # Mode pemeliharaan (saklar PLKK_MAINTENANCE_MODE; 404 bila mati) + health check tanpa data.
    path("pemeliharaan/", include("apps.core.urls_pemeliharaan")),
    path("sehat/", pemeliharaan.sehat, name="sehat"),
    path("akun/", include("apps.accounts.urls")),
    # Dashboard monitoring nasional (login + izin tersendiri; tidak ditautkan dari halaman mana pun).
    path(f"{settings.MONITORING_URL_PREFIKS}/", include("apps.monitoring.urls")),
    path("faskes/", include("apps.faskes.urls")),
    path("plkb/", include("apps.plkb.urls")),
    path("kredensial/<int:pk>/pratama/", include("apps.pratama.urls")),
    path("kredensial/<int:pk>/legalitas/dokumen/", include("apps.documents.urls")),
    path("kredensial/<int:pk>/sdm/", include("apps.sdm.urls")),
    path("kredensial/<int:pk>/sarana-prasarana/", include("apps.sarpras.urls")),
    path("kredensial/<int:pk>/aspek-lainnya/", include("apps.aspek_lainnya.urls")),
    path("kredensial/<int:pk>/dokumen-akhir/", include("apps.export_pdf.urls")),
    path("", include("apps.kredensial.urls")),
]
