from django.urls import path
from . import views

app_name = "plkb"
urlpatterns = [
    path("baru/", views.BuatView.as_view(), name="baru"),
    path("api/kantor/", views.api_kantor, name="api_kantor"),
    path("<uuid:pk>/", views.DetailView.as_view(), name="detail"),
    path("<uuid:pk>/formulir/", views.FormulirView.as_view(), name="formulir"),
    path("<uuid:pk>/hasil/", views.HasilView.as_view(), name="hasil"),
    path("<uuid:pk>/pdf/", views.PdfView.as_view(), name="pdf"),
]
