from django.urls import path
from .views import FormulirView, HasilView, PdfView, SimpanRekapView, UploadRekapView

app_name = "pratama"
urlpatterns = [path("", FormulirView.as_view(), name="formulir"), path("hasil/", HasilView.as_view(), name="hasil"),
               path("pdf/", PdfView.as_view(), name="pdf"),
               path("rekap-sip/simpan/", SimpanRekapView.as_view(), name="simpan_rekap_sip"),
               path("rekap-sip/upload/", UploadRekapView.as_view(), name="upload_rekap_sip")]
