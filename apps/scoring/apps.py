from django.apps import AppConfig


class ScoringConfig(AppConfig):
    """Perhitungan nilai kredensial (belum diimplementasikan).

    Rencana: aturan penilaian ditulis sebagai fungsi Python murni (tanpa
    request/template) agar mudah diuji dan diubah; view hanya memanggilnya.
    Lihat docs/ARSITEKTUR.md.
    """

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.scoring"
    verbose_name = "Scoring"
