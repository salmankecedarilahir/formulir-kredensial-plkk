from django.db import migrations


def buat_aspek_lainnya(registry, schema_editor):
    """Baris Aspek Lainnya kosong (semua BELUM_DIJAWAB, belum dinilai) untuk kredensial yang dibuat sebelum Tahap 6."""
    Kredensial = registry.get_model("kredensial", "Kredensial")
    AspekLainnya = registry.get_model("aspek_lainnya", "AspekLainnya")
    ada = set(AspekLainnya.objects.values_list("kredensial_id", flat=True))
    AspekLainnya.objects.bulk_create(
        AspekLainnya(kredensial_id=pk) for pk in Kredensial.objects.values_list("pk", flat=True) if pk not in ada
    )


class Migration(migrations.Migration):

    dependencies = [
        ("aspek_lainnya", "0001_aspek_lainnya"),
        ("kredensial", "0003_aspek_legalitas"),
    ]

    operations = [migrations.RunPython(buat_aspek_lainnya, migrations.RunPython.noop)]
