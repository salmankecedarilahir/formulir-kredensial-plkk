from django.urls import path

from . import views

app_name = "aspek_lainnya"

# Di-include di bawah "kredensial/<int:pk>/aspek-lainnya/" (config/urls.py).
urlpatterns = [
    path("", views.AspekLainnyaView.as_view(), name="aspek_lainnya"),
]
