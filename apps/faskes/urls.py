from django.urls import path

from . import views

app_name = "faskes"

urlpatterns = [
    path("api/kantor/", views.api_kantor, name="api_kantor"),
    path("api/faskes/", views.api_faskes, name="api_faskes"),
    path("<int:pk>/klasifikasi/", views.KlasifikasiFaskesView.as_view(), name="klasifikasi"),
]
