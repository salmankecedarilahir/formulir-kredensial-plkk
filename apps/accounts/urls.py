from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("masuk/", views.masuk, name="masuk"),
    path("google/", views.google_mulai, name="google_mulai"),
    path("google/callback/", views.google_callback, name="google_callback"),
    path("keluar/", views.keluar, name="keluar"),
]
