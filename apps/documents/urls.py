from django.urls import path

from . import views

app_name = "documents"

# Di-include di bawah "kredensial/<int:pk>/legalitas/dokumen/" (config/urls.py).
urlpatterns = [
    path("bukti/<slug:jenis>/upload/", views.UploadBuktiView.as_view(), name="upload_bukti"),
    path("<int:dok>/baca-sip/", views.BacaSipView.as_view(), name="baca_sip"),
    path("<slug:jenis>/upload/", views.UploadDokumenView.as_view(), name="upload"),
    path("<int:dok>/ganti/", views.GantiDokumenView.as_view(), name="ganti"),
    path("<int:dok>/proses/", views.ProsesUlangDokumenView.as_view(), name="proses"),
    path("<int:dok>/konfirmasi/", views.KonfirmasiDokumenView.as_view(), name="konfirmasi"),
    path("<int:dok>/unduh/", views.UnduhDokumenView.as_view(), name="unduh"),
]
