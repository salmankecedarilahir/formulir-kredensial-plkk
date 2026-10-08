from django.apps import AppConfig


class AspekLainnyaConfig(AppConfig):
    """Aspek Lainnya (Tahap 6).

    Jawaban per butir sesuai bagian "D. ASPEK LAINNYA" formulir resmi. Definisi butir/pilihan/nilai
    ada di katalog.py; aturan nilai di apps/scoring/aspek_lainnya.py.
    """

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.aspek_lainnya"
    verbose_name = "Aspek Lainnya"
