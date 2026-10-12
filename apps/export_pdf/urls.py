from django.urls import path

from . import views

app_name = "export_pdf"

# Di-include di bawah "kredensial/<int:pk>/dokumen-akhir/" (config/urls.py).
urlpatterns = [
    path("generate/", views.GenerateExportView.as_view(), name="generate"),
    path("v<int:versi>/unduh/", views.UnduhExportView.as_view(), name="unduh"),
    path("v<int:versi>/bertanda-tangan/upload/", views.UploadPDFBertandaTanganView.as_view(), name="upload_ttd"),
    path("v<int:versi>/bertanda-tangan/r<int:revisi>/unduh/", views.UnduhPDFBertandaTanganView.as_view(), name="unduh_ttd"),
]
