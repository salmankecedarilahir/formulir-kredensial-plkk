"""Rute mode pemeliharaan. Semua view menjawab 404 bila PLKK_MAINTENANCE_MODE mati (lihat apps/core/pemeliharaan.py)."""

from django.urls import path

from . import pemeliharaan

app_name = "pemeliharaan"

urlpatterns = [
    path("", pemeliharaan.halaman, name="halaman"),
    path("masuk/", pemeliharaan.masuk, name="masuk"),
    path("keluar/", pemeliharaan.keluar, name="keluar"),
    path("ganti-akun/", pemeliharaan.ganti_akun, name="ganti_akun"),
    path("ping/", pemeliharaan.ping, name="ping"),
]
