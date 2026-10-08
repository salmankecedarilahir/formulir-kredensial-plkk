from django.apps import AppConfig


class SdmConfig(AppConfig):
    """Aspek Sumber Daya Manusia (Tahap 4).

    Daftar dokter aktif bertahap (upload -> ekstraksi/OCR lokal -> kandidat ->
    Verifikasi Tahap 1 -> Review -> Verifikasi Tahap 2 -> daftar FINAL) dan
    pilihan manual tenaga kesehatan, tenaga lainnya, dan sertifikasi. Jumlah
    dokter dihitung dari daftar final; aturan nilai ada di apps/scoring/sdm.py.
    """

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.sdm"
    verbose_name = "Aspek SDM"
