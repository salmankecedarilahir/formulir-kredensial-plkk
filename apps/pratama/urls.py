from django.urls import path
from .views import FormulirView, HasilView, PdfView

app_name = "pratama"
urlpatterns = [path("", FormulirView.as_view(), name="formulir"), path("hasil/", HasilView.as_view(), name="hasil"),
               path("pdf/", PdfView.as_view(), name="pdf")]
