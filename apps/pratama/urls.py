from django.urls import path
from .views import FormulirView, HasilView

app_name = "pratama"
urlpatterns = [path("", FormulirView.as_view(), name="formulir"), path("hasil/", HasilView.as_view(), name="hasil")]
