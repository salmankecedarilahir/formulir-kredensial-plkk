"""URLconf KHUSUS TES: memasang Django admin kembali untuk menguji proteksi ModelAdmin (hanya-baca/append-only).

Aplikasi sebenarnya (config/urls.py) TIDAK memasang /admin/ sehingga tidak ada halaman login yang dapat diakses.
"""

from django.contrib import admin
from django.urls import path

from config.urls import urlpatterns as urlpatterns_aplikasi

urlpatterns = [path("admin/", admin.site.urls), *urlpatterns_aplikasi]
