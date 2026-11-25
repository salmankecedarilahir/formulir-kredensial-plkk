from django.urls import path

from . import views

app_name = "sdm"

# Di-include di bawah "kredensial/<int:pk>/sdm/" (config/urls.py).
urlpatterns = [
    path("", views.SDMView.as_view(), name="sdm"),
    path("review/", views.ReviewFinalView.as_view(), name="review"),
    path("rekap-sip/upload/", views.UploadRekapSipView.as_view(), name="upload_rekap_sip"),
    path("rekap-sip/template-excel/", views.TemplateRekapExcelView.as_view(), name="template_rekap_sip"),
    path("rekap-sip/simpan/", views.SimpanRekapView.as_view(), name="simpan_rekap_sip"),
    path("rekap-sip/<int:dok>/baca-teks/", views.BacaTeksRekapSipView.as_view(), name="baca_teks_rekap_sip"),
    path("dokumen/upload/", views.UploadDaftarDokterView.as_view(), name="upload"),
    path("dokumen/<int:dok>/proses/", views.ProsesDaftarDokterView.as_view(), name="proses"),
    path("dokumen/<int:dok>/keluarkan/", views.KeluarkanDokumenView.as_view(), name="keluarkan"),
    path("kandidat/", views.SimpanKandidatView.as_view(), name="kandidat"),
    path("kandidat/tambah/", views.TambahDokterView.as_view(), name="tambah"),
    path("kandidat/<int:kandidat>/hapus/", views.HapusKandidatView.as_view(), name="hapus"),
    path("kandidat/<int:kandidat>/pulihkan/", views.PulihkanKandidatView.as_view(), name="pulihkan"),
    path("duplikat/gabung/", views.GabungDuplikatView.as_view(), name="gabung"),
    path("duplikat/pisah/", views.TetapPisahView.as_view(), name="pisah"),
    path("kembali-tahap-1/", views.KembaliTahap1View.as_view(), name="kembali_tahap_1"),
]
