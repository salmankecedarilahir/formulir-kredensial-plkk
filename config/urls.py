"""URL utama project.

Catatan: folder storage/ (MEDIA_ROOT) sengaja tidak disajikan lewat URL publik
karena berisi dokumen kredensial. Unduhan dokumen nantinya lewat view yang
wajib login.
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
    path("", include("apps.kredensial.urls")),
]
