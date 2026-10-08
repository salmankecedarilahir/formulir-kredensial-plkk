from django.urls import path

from . import views

app_name = "sarpras"

# Di-include di bawah "kredensial/<int:pk>/sarana-prasarana/" (config/urls.py).
urlpatterns = [
    path("", views.SarprasView.as_view(), name="sarpras"),
]
