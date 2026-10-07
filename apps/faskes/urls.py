from django.urls import path

from . import views

app_name = "faskes"

urlpatterns = [
    path("api/faskes/", views.api_faskes, name="api_faskes"),
]
