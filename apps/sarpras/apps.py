from django.apps import AppConfig


class SarprasConfig(AppConfig):
    """Aspek Sarana dan Prasarana (Tahap 5).

    Jawaban per butir sesuai bagian "C. ASPEK SARANA DAN PRASARANA" formulir resmi. Definisi
    butir/pilihan/nilai ada di katalog.py; aturan nilai di apps/scoring/sarpras.py.
    """

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.sarpras"
    verbose_name = "Aspek Sarana dan Prasarana"
