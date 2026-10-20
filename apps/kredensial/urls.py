from django.urls import path

from . import views

app_name = "kredensial"

urlpatterns = [
    path("", views.DashboardView.as_view(), name="dashboard"),
    path("kredensial/baru/", views.KredensialBaruView.as_view(), name="baru"),
    path("kredensial/<int:pk>/", views.KredensialDetailView.as_view(), name="detail"),
    path("kredensial/<int:pk>/hapus/", views.HapusKredensialView.as_view(), name="hapus"),
    path("kredensial/<int:pk>/identitas/", views.IdentitasView.as_view(), name="identitas"),
    path("kredensial/<int:pk>/legalitas/", views.LegalitasView.as_view(), name="legalitas"),
    path("kredensial/<int:pk>/review/", views.ReviewView.as_view(), name="review"),
]
