"""URL utama project.

Catatan: folder storage/ (MEDIA_ROOT) sengaja tidak disajikan lewat URL publik
karena berisi dokumen kredensial. Unduhan dokumen hanya lewat view
documents:unduh dan export_pdf:unduh / export_pdf:unduh_ttd yang wajib login admin
dan memeriksa kepemilikan kredensial (dan versi export).
"""

from django.contrib import admin
from django.urls import include, path

admin.site.site_header = "Admin Kredensial PLKK"
admin.site.site_title = "Admin Kredensial PLKK"
admin.site.index_title = "Pengelolaan data"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/", include("apps.accounts.urls")),
    path("faskes/", include("apps.faskes.urls")),
    path("kredensial/<int:pk>/legalitas/dokumen/", include("apps.documents.urls")),
    path("kredensial/<int:pk>/sdm/", include("apps.sdm.urls")),
    path("kredensial/<int:pk>/sarana-prasarana/", include("apps.sarpras.urls")),
    path("kredensial/<int:pk>/aspek-lainnya/", include("apps.aspek_lainnya.urls")),
    path("kredensial/<int:pk>/dokumen-akhir/", include("apps.export_pdf.urls")),
    path("", include("apps.kredensial.urls")),
]
